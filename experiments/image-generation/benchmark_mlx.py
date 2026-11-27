#!/usr/bin/env python3
"""Isolated MFLUX/MLX diffusion benchmark for the existing Z-Image NSFW v2 Q8.

Reuses a Diffusers benchmark's saved Quanto INT8 prompt embeddings. The encoder
is NOT replaced by MLX in this experiment. GGUF weights are dequantized tensor
by tensor and requantized to MLX affine 8-bit, with strict name/shape checks.
This is not a bit-identical quantization conversion or an all-MLX pipeline.
"""

import argparse
import gc
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PACKAGES = (
    "mflux==0.24.0",
    "mlx==0.32.2",
    "torch==2.15.0",
    "transformers==5.24.1",
    "huggingface-hub==1.32.0",
    "psutil==7.2.2",
    "gguf==0.19.0",
)
SOURCE_SHA = "e5924b423618390e72ba478997307fa1a7e8d85aaa755c6e2dd57bbeb6430034"
RECIPE = {
    "version": 1,
    "source_sha256": SOURCE_SHA,
    "mflux": "0.24.0",
    "mlx": "0.32.2",
    "bits": 8,
    "group_size": 64,
    "mode": "affine",
    "float_dtype": "bfloat16",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def prepare_runtime(root):
    python = root / "runtime/bin/python"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(root / "runtime")], check=True)
    wanted = dict(item.split("==") for item in PACKAGES)
    command = (
        "from importlib.metadata import version; import json; print(json.dumps({p:version(p) for p in "
        + repr(list(wanted))
        + "}))"
    )
    probe = subprocess.run(
        [str(python), "-I", "-c", command], check=False, capture_output=True, text=True
    )
    if probe.returncode or json.loads(probe.stdout) != wanted:
        subprocess.run([str(python), "-I", "-m", "pip", "install", *PACKAGES], check=True)
    return python


def conversion_ready(folder):
    try:
        manifest = json.loads((folder / "conversion.json").read_text())
        if manifest["recipe"] != RECIPE or not manifest["files"]:
            return False
        for name, digest in manifest["files"].items():
            if Path(name).name != name or sha256(folder / name) != digest:
                return False
        return True
    except (OSError, ValueError, KeyError):
        return False


def source_to_diffusers(name):
    for old, new in (
        ("final_layer.", "all_final_layer.2-1."),
        ("x_embedder.", "all_x_embedder.2-1."),
        (".attention.out.bias", ".attention.to_out.0.bias"),
        (".attention.k_norm.weight", ".attention.norm_k.weight"),
        (".attention.q_norm.weight", ".attention.norm_q.weight"),
        (".attention.out.weight", ".attention.to_out.0.weight"),
        ("model.diffusion_model.", ""),
    ):
        name = name.replace(old, new)
    return name


def convert(args):
    import gguf
    import mlx.core as mx
    import numpy as np
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper
    from mflux.models.z_image.model.z_image_transformer.transformer import (
        ZImageTransformer,
    )
    from mflux.models.z_image.weights.z_image_weight_mapping import ZImageWeightMapping
    from mlx.utils import tree_flatten

    target = args.experiment / "transformer-mlx-q8"
    if conversion_ready(target):
        print("Existing MLX conversion verified.", flush=True)
        return
    source = args.bundle / "transformer-gguf/z_image_nsfw_v2-Q8_0.gguf"
    if sha256(source) != SOURCE_SHA:
        raise RuntimeError("Source GGUF checksum mismatch.")
    if shutil.disk_usage(args.experiment).free < 8 * 1024**3:
        raise RuntimeError(
            "Conversion needs at least 8 GiB of free disk space for its quantized output."
        )
    staging = Path(tempfile.mkdtemp(prefix=".converting-", dir=args.experiment))
    started = time.monotonic()
    try:
        with mx.stream(mx.cpu):
            model = ZImageTransformer()
            shapes = {name: tuple(value.shape) for name, value in tree_flatten(model.parameters())}
            del model
            gc.collect()
            mapping = WeightMapper._build_flat_mapping(
                ZImageWeightMapping.get_transformer_mapping(), 4, 30
            )
            reader = gguf.GGUFReader(str(source))
            seen = set()
            skipped = []
            buffer = {}
            buffer_bytes = 0
            files = {}
            shard_number = 0

            def flush():
                nonlocal buffer, buffer_bytes, shard_number
                if not buffer:
                    return
                shard_number += 1
                path = staging / f"transformer-{shard_number:03d}.safetensors"
                mx.save_safetensors(str(path), buffer)
                files[path.name] = sha256(path)
                buffer = {}
                buffer_bytes = 0
                mx.clear_cache()
                gc.collect()

            for index, tensor in enumerate(reader.tensors, 1):
                name = source_to_diffusers(tensor.name)
                if name == "norm_final.weight":
                    skipped.append(name)
                    continue
                data = gguf.quants.dequantize(tensor.data, tensor.tensor_type)
                pieces = [(name, data)]
                if ".attention.qkv.weight" in name:
                    pieces = [
                        (
                            name.replace(".attention.qkv.weight", f".attention.to_{part}.weight"),
                            value,
                        )
                        for part, value in zip(("q", "k", "v"), np.split(data, 3, axis=0))
                    ]
                for key, values in pieces:
                    targets = mapping.get(key)
                    if not targets:
                        raise ValueError(f"Unmapped source weight: {key}")
                    for destination, transform in targets:
                        if destination in seen:
                            raise ValueError(f"Duplicate destination weight: {destination}")
                        array = mx.array(values).astype(mx.bfloat16)
                        if transform:
                            array = transform(array)
                        if destination in ("x_pad_token", "cap_pad_token") and array.ndim == 1:
                            array = array[None, :]
                        if tuple(array.shape) != shapes.get(destination):
                            raise ValueError(
                                f"Shape mismatch {destination}: {array.shape}, expected {shapes.get(destination)}"
                            )
                        seen.add(destination)
                        if destination.endswith(".weight") and array.ndim == 2:
                            q, scales, biases = mx.quantize(array, group_size=64, bits=8)
                            mx.eval(q, scales, biases)
                            prefix = destination[: -len("weight")]
                            additions = {
                                destination: q,
                                prefix + "scales": scales,
                                prefix + "biases": biases,
                            }
                        else:
                            mx.eval(array)
                            additions = {destination: array}
                        buffer.update(additions)
                        buffer_bytes += sum(value.nbytes for value in additions.values())
                        if buffer_bytes >= 256 * 1024**2:
                            flush()
                del data, pieces, array, additions
                if index % 25 == 0:
                    print(f"Converted {index}/{len(reader.tensors)} source tensors", flush=True)
            if seen != set(shapes):
                raise ValueError(f"Missing weights: {sorted(set(shapes) - seen)}")
            flush()
            write_json(
                staging / "conversion.json",
                {
                    "recipe": RECIPE,
                    "files": files,
                    "parameter_count": len(seen),
                    "skipped": skipped,
                    "conversion_seconds": time.monotonic() - started,
                    "note": "GGUF Q8 dequantization followed by MLX affine Q8; not bit-identical.",
                },
            )
        if target.exists():
            target.rename(target.with_name(target.name + f".old-{time.time_ns()}"))
        staging.replace(target)
        print(
            f"Converted {len(seen)} model parameters in {time.monotonic() - started:.1f}s. Saved {len(files)} shards.",
            flush=True,
        )
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def generate(args):
    import threading

    import mlx.core as mx
    import psutil
    from mflux.models.common.compute_precision import ComputePrecision
    from mflux.models.common.config import ModelConfig
    from mflux.models.common.vae.block_decoder import VAEBlockDecoder
    from mflux.models.common.weights.loading.safetensors_reader import SafetensorsReader
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper
    from mflux.models.z_image.model.z_image_transformer.transformer import (
        ZImageTransformer,
    )
    from mflux.models.z_image.model.z_image_vae.vae import VAE
    from mflux.models.z_image.variants.z_image import ZImage
    from mflux.models.z_image.weights.z_image_weight_mapping import ZImageWeightMapping
    from mflux.models.z_image.z_image_initializer import ZImageInitializer
    from mlx import nn
    from mlx.utils import tree_flatten

    converted = args.experiment / "transformer-mlx-q8"
    if not conversion_ready(converted):
        raise RuntimeError("MLX weights are incomplete; run conversion first.")
    reference = json.loads((args.reference / "benchmark.json").read_text())
    started = time.monotonic()
    mx.set_cache_limit(256 * 1024**2)
    mx.reset_peak_memory()
    stop = threading.Event()
    peak_rss = [0]
    process = psutil.Process()

    def sample():
        while not stop.is_set():
            peak_rss[0] = max(peak_rss[0], process.memory_info().rss)
            stop.wait(0.2)

    monitor = threading.Thread(target=sample, daemon=True)
    monitor.start()

    class CachedPromptZImage(ZImage):
        def __init__(self):
            nn.Module.__init__(self)
            ZImageInitializer._init_config(self, ModelConfig.z_image_turbo())
            self.small_text_encoder = False
            self.ssd_stream = False
            self.text_encoder = None
            self.bits = 8
            self.lora_paths = []
            self.lora_scales = []
            self.float32 = False
            self.compute_precision = ComputePrecision()
            self.transformer = ZImageTransformer()
            # Structuring is lazy; all initialized random parameters are replaced
            # and strict-loaded before any transformer evaluation.
            nn.quantize(self.transformer, group_size=64, bits=8)
            expected = dict(tree_flatten(self.transformer.parameters()))
            weights = {}
            manifest = json.loads((converted / "conversion.json").read_text())
            for name in manifest["files"]:
                weights.update(mx.load(str(converted / name)))
            if set(weights) != set(expected):
                raise RuntimeError(
                    f"Quantized parameter mismatch: missing {set(expected) - set(weights)}, extra {set(weights) - set(expected)}"
                )
            for name, value in weights.items():
                if value.shape != expected[name].shape:
                    raise ValueError(f"Quantized shape mismatch: {name}")
            self.transformer.load_weights(list(weights.items()), strict=True)
            del expected, weights
            self.transformer.set_float32(False)
            self.vae = VAE()
            self.vae.decode_mode = VAEBlockDecoder.LOW_MEMORY
            raw = SafetensorsReader.read_directory(args.bundle / "base/vae")
            mapped = WeightMapper.apply_mapping(
                raw, ZImageWeightMapping.get_vae_mapping(), num_blocks=4
            )
            self.vae.load_weights(tree_flatten(mapped), strict=True)
            del raw, mapped
            cached = mx.load(str(args.reference / "prompt.safetensors"))["prompt_embeds"]
            self.cached_prompt = cached.astype(mx.bfloat16)
            mx.eval(self.transformer.parameters(), self.vae.parameters(), self.cached_prompt)

        def _encode_prompts(self, *, prompt, negative_prompt, guidance):
            return self.cached_prompt, None

    print("Loading converted fine-tuned transformer and local VAE…", flush=True)
    model = CachedPromptZImage()

    class Progress:
        def call_in_loop(self, t, seed, prompt, latents, config, time_steps):
            if not bool(mx.all(mx.isfinite(latents)).item()):
                raise RuntimeError("MLX produced non-finite latents.")
            mx.synchronize()
            print(
                f"Step {t + 1}/{args.steps}: {time.monotonic() - generate_started:.1f}s", flush=True
            )

    model.callbacks.register(Progress())
    gc.collect()
    mx.clear_cache()
    load_seconds = time.monotonic() - started
    print(
        f"Loaded in {load_seconds:.1f}s; generating {args.size}×{args.size}, {args.steps} steps…",
        flush=True,
    )
    generate_started = time.monotonic()
    try:
        if args.controls:
            controls = mx.load(str(args.controls / "controls.safetensors"))
            metadata = json.loads((args.controls / "controls.json").read_text())
            if metadata["size"] != args.size or metadata["steps"] != args.steps:
                raise ValueError("Controls size/steps do not match this run.")
            latents = controls["initial_noise"][0][:, None, :, :].astype(mx.float32)
            mx.save_safetensors(
                str(args.output / "step-00.safetensors"), {"latents": latents[:, 0][None]}
            )
            for step in range(args.steps):
                prediction = model.transformer(
                    x=latents.astype(mx.bfloat16),
                    timestep=controls["model_timesteps"][step : step + 1],
                    sigmas=controls["sigmas"],
                    cap_feats=model.cached_prompt,
                )
                latents = latents + prediction.astype(mx.float32) * controls["dt"][step]
                mx.eval(latents)
                if not bool(mx.all(mx.isfinite(latents)).item()):
                    raise RuntimeError("Non-finite controlled MLX latents.")
                mx.save_safetensors(
                    str(args.output / f"step-{step + 1:02d}.safetensors"),
                    {"latents": latents[:, 0][None]},
                )
                print(
                    f"Matched MLX step {step + 1}/{args.steps}: {time.monotonic() - generate_started:.1f}s",
                    flush=True,
                )
            write_json(
                args.output / "benchmark.json",
                {
                    "engine": "mflux-controlled-fp32-euler",
                    "load_seconds": load_seconds,
                    "denoise_seconds": time.monotonic() - generate_started,
                    "peak_mlx_bytes": mx.get_peak_memory(),
                    "controls": str(args.controls),
                    "note": "Explicit FP32 Euler diagnostic; shared Diffusers VAE decoding runs separately.",
                },
            )
            return
        batch = (
            json.loads(args.batch_jobs.read_text())
            if args.batch_jobs
            else [{"reference": str(args.reference), "output": str(args.output)}]
        )
        if not isinstance(batch, list) or not batch:
            raise ValueError("Batch jobs must be a nonempty list.")
        for job in batch:
            args.reference = Path(job["reference"]).expanduser().resolve()
            args.output = Path(job["output"]).expanduser().resolve()
            args.output.mkdir(parents=True, exist_ok=True)
            reference = json.loads((args.reference / "benchmark.json").read_text())
            model.cached_prompt = mx.load(str(args.reference / "prompt.safetensors"))[
                "prompt_embeds"
            ].astype(mx.bfloat16)
            mx.eval(model.cached_prompt)
            mx.clear_cache()
            generate_started = time.monotonic()
            print(f"Generating {args.output.name}: {reference['prompt']}", flush=True)
            result = model.generate_image(
                seed=reference["seed"],
                prompt=reference["prompt"],
                width=args.size,
                height=args.size,
                num_inference_steps=args.steps,
                guidance=0.0,
            )
            mx.synchronize()
            seconds = time.monotonic() - generate_started
            result.image.save(args.output / "image.png")
            report = {
                "engine": "mflux-mlx",
                "recipe": RECIPE,
                "size": args.size,
                "steps": args.steps,
                "seed": reference["seed"],
                "prompt": reference["prompt"],
                "reference": str(args.reference),
                "load_seconds": load_seconds,
                "generation_seconds": seconds,
                "worker_seconds": time.monotonic() - started,
                "peak_mlx_bytes": mx.get_peak_memory(),
                "sampled_peak_rss_bytes": peak_rss[0],
                "memory_scope": "Cumulative worker peak across the batch; load_seconds is shared, not per-image.",
                "scope": "MLX diffusion and VAE only; uses existing Quanto INT8 embeddings. Not an all-MLX encoder benchmark.",
                "comparison_note": "MLX requantization and RNG/scheduler implementations may change images; seed does not ensure pixel matching.",
            }
            write_json(args.output / "benchmark.json", report)
            reference_image = args.reference / "image.png"
            if reference_image.exists():
                shutil.copy2(reference_image, args.output / "diffusers-reference.png")
                (args.output / "index.html").write_text(
                    '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    "<title>MFLUX backend experiment</title><style>body{font:16px system-ui;background:#18181b;color:#eee;margin:24px}"
                    ".row{display:flex;gap:20px;flex-wrap:wrap}figure{flex:1;min-width:280px;margin:0}img{width:100%;height:auto}a{color:#acf}</style>"
                    "<h1>Diffusers reference vs MFLUX/MLX experiment</h1>"
                    f"<p>{html.escape(reference['prompt'])}</p>"
                    f"<p>MLX generation: {seconds:.2f}s; model load: {load_seconds:.2f}s. "
                    f"MLX peak allocation: {report['peak_mlx_bytes'] / 1e9:.2f} GB.</p>"
                    "<p>The same saved Quanto INT8 prompt embeddings are used. Diffusion weights were requantized from GGUF Q8 to MLX Q8. "
                    "RNG and scheduler implementations may differ; matching seed does not mean matching pixels. "
                    "This does not benchmark an MLX text encoder. The reference is an earlier run, not a simultaneous controlled timing.</p>"
                    '<div class="row"><figure><a href="diffusers-reference.png"><img src="diffusers-reference.png"></a><figcaption>Earlier Diffusers reference</figcaption></figure>'
                    '<figure><a href="image.png"><img src="image.png"></a><figcaption>MFLUX/MLX diffusion + VAE</figcaption></figure></div></html>'
                )
            print(json.dumps(report), flush=True)
    finally:
        stop.set()
        monitor.join(timeout=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    parser.add_argument(
        "--reference",
        type=Path,
        help="Existing benchmark image folder with prompt.safetensors and benchmark.json",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--size", type=int, choices=(256, 512, 768, 1024), default=768)
    parser.add_argument("--steps", type=int, choices=range(1, 51), default=9, metavar="1-50")
    parser.add_argument(
        "--controls", type=Path, help="Shared noise/schedule directory for a controlled diagnostic"
    )
    parser.add_argument(
        "--batch-jobs",
        type=Path,
        help="JSON reference/output pairs; shares one transformer and VAE load",
    )
    parser.add_argument("--convert-only", action="store_true")
    parser.add_argument("--worker", choices=("convert", "generate"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.batch_jobs and args.controls:
        parser.error("Batch generation and controlled diagnostics are separate modes.")
    args.bundle = args.bundle.expanduser().resolve()
    args.experiment = args.bundle.parent / "mflux-z-image"
    args.experiment.mkdir(parents=True, exist_ok=True)
    args.output = (
        (args.output or args.experiment / "results" / time.strftime("%Y%m%d-%H%M%S"))
        .expanduser()
        .resolve()
    )
    args.output.mkdir(parents=True, exist_ok=True)
    if args.reference is None:
        candidates = sorted(
            (args.bundle / "results").glob("portrait-resolutions-*/portrait-768"), reverse=True
        )
        if not candidates:
            parser.error("Provide --reference with an existing portrait benchmark folder.")
        args.reference = candidates[0]
    args.reference = args.reference.expanduser().resolve()
    for name in ("benchmark.json", "prompt.safetensors"):
        if not (args.reference / name).is_file():
            parser.error(f"Missing reference file: {args.reference / name}")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    if args.worker == "convert":
        convert(args)
        return
    if args.worker == "generate":
        generate(args)
        return
    python = prepare_runtime(args.experiment)
    phase_seconds = {}
    for phase in ("convert",) if args.convert_only else ("convert", "generate"):
        command = [
            str(python),
            "-I",
            str(Path(__file__).resolve()),
            "--worker",
            phase,
            "--bundle",
            str(args.bundle),
            "--reference",
            str(args.reference),
            "--output",
            str(args.output),
            "--size",
            str(args.size),
            "--steps",
            str(args.steps),
        ]
        if args.batch_jobs and phase == "generate":
            command += ["--batch-jobs", str(args.batch_jobs.resolve())]
        if args.controls and phase == "generate":
            command += ["--controls", str(args.controls.resolve())]
        phase_started = time.monotonic()
        child = subprocess.Popen(command)
        try:
            child.wait(timeout=2400)
        except BaseException:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            raise
        phase_seconds[phase] = time.monotonic() - phase_started
        if child.returncode:
            raise RuntimeError(
                f"{phase} exited {child.returncode}; original models remain unchanged."
            )
    write_json(
        args.output / "runner.json",
        {
            "process_seconds": phase_seconds,
            "note": "Includes process startup and conversion-cache checks; excludes installing dependencies.",
        },
    )
    print(f"\nMFLUX experiment output: {args.output}")


if __name__ == "__main__":
    main()

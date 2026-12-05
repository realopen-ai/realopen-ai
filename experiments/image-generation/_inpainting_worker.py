"""Private subprocess stages for benchmark_inpainting.py; no application API imports."""

import gc
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from benchmark_inpainting import ADAPTER, PROJECT, control_layout, sha256, write_json  # noqa: E402


class Metrics:
    def __init__(self):
        import psutil

        self.process = psutil.Process()
        self.psutil = psutil
        self.stop = threading.Event()
        self.rss = 0
        self.torch_metal = 0
        self.swap_start = psutil.swap_memory().used
        self.thread = threading.Thread(target=self.sample, daemon=True)
        self.thread.start()

    def sample(self):
        while not self.stop.is_set():
            self.rss = max(self.rss, self.process.memory_info().rss)
            torch = sys.modules.get("torch")
            if torch and torch.backends.mps.is_available():
                self.torch_metal = max(self.torch_metal, torch.mps.driver_allocated_memory())
            self.stop.wait(0.2)

    def finish(self):
        self.stop.set()
        self.thread.join(timeout=2)
        return {
            "peak_rss_bytes": max(self.rss, self.process.memory_info().rss),
            "sampled_torch_metal_driver_bytes": self.torch_metal,
            "swap_used_delta_bytes": self.psutil.swap_memory().used - self.swap_start,
            "note": "RSS overlaps Metal allocations; these numbers are not additive. Swap delta is system-wide.",
        }


def download(request):
    from huggingface_hub import hf_hub_download

    folder = Path(request["weights"])
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ADAPTER["file"]
    if not target.exists() or sha256(target) != ADAPTER["sha256"]:
        import shutil

        if shutil.disk_usage(folder).free < ADAPTER["bytes"] + 512 * 1024**2:
            raise RuntimeError("The adapter download needs at least 2.6 GB of free disk space.")
        target = Path(
            hf_hub_download(
                repo_id=ADAPTER["repo"],
                filename=ADAPTER["file"],
                revision=ADAPTER["revision"],
                local_dir=folder,
                token=False,
                force_download=target.exists(),
            )
        )
    if target.stat().st_size != ADAPTER["bytes"] or sha256(target) != ADAPTER["sha256"]:
        raise RuntimeError("Adapter checksum mismatch. No inference was run.")
    write_json(folder / "adapter.json", ADAPTER)
    print("Pinned Lite adapter verified.", flush=True)


def inputs(request):
    from PIL import Image, ImageOps

    output = Path(request["output"])
    size = request["settings"]["size"]
    with Image.open(request["source"]) as original, Image.open(request["mask"]) as mask:
        source = ImageOps.exif_transpose(original)
        if source.width * source.height > 16_000_000 or getattr(original, "n_frames", 1) != 1:
            raise ValueError("Choose a still source under 16 megapixels.")
        if source.size != mask.size:
            raise ValueError("Mask dimensions must match the oriented source.")
        if getattr(mask, "n_frames", 1) != 1:
            raise ValueError("Choose a still mask.")
        rgba = source.convert("RGBA")
        white = Image.new("RGBA", rgba.size, "white")
        source = Image.alpha_composite(white, rgba).convert("RGB")
        rgba = mask.convert("RGBA")
        black = Image.new("RGBA", rgba.size, "black")
        selection = (
            Image.alpha_composite(black, rgba).convert("L").point(lambda x: 255 if x >= 128 else 0)
        )
        source = ImageOps.fit(source, (size, size), method=Image.Resampling.LANCZOS)
        selection = ImageOps.fit(selection, (size, size), method=Image.Resampling.NEAREST)
        if selection.getbbox() is None:
            raise ValueError("Mask has no editable pixels after cropping.")
        source.save(output / "source.png")
        selection.save(output / "mask.png")


def encode(request):
    # Reuse the installed, tested Quanto encoder in a separate process. No model-manager calls.
    path = PROJECT / "backend/app/services/images/apple_image_worker.py"
    spec = importlib.util.spec_from_file_location("installed_apple_encoder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output = Path(request["output"])
    metrics = Metrics()
    started = time.monotonic()
    if not module.encoder_ready(Path(request["assets"]) / "text-encoder-quanto-int8"):
        raise RuntimeError("Installed Quanto encoder failed provenance/checksum validation.")
    module.main(
        {
            "operation": "encode",
            "root": request["assets"],
            "hf_home": str(output / "hf-offline"),
            "prompt": request["settings"]["prompt"],
            "embedding": str(output / "prompt.safetensors"),
        }
    )
    write_json(
        output / "encoder-report.json",
        {
            "seconds": time.monotonic() - started,
            "memory": metrics.finish(),
            "packages": versions(("torch", "transformers", "optimum-quanto")),
        },
    )


def versions(names):
    return {name: importlib.metadata.version(name) for name in names}


def base_model(assets, embedding):
    import mlx.core as mx
    from mlx import nn
    from mlx.utils import tree_flatten
    from mflux.models.common.weights.loading.safetensors_reader import SafetensorsReader
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper
    from mflux.models.common.vae.block_decoder import VAEBlockDecoder
    from mflux.models.z_image.model.z_image_transformer.transformer import ZImageTransformer
    from mflux.models.z_image.model.z_image_vae.vae import VAE
    from mflux.models.z_image.weights.z_image_weight_mapping import ZImageWeightMapping
    from benchmark_mlx import conversion_ready

    converted = assets / "transformer-mlx-q8"
    if not conversion_ready(converted):
        raise RuntimeError("Existing NSFW Q8 conversion failed provenance/checksum validation.")
    transformer = ZImageTransformer()
    nn.quantize(transformer, group_size=64, bits=8)
    expected = dict(tree_flatten(transformer.parameters()))
    weights = {}
    manifest = json.loads((converted / "conversion.json").read_text())
    for name in manifest["files"]:
        weights.update(mx.load(str(converted / name)))
    if set(weights) != set(expected) or any(
        weights[k].shape != expected[k].shape for k in expected
    ):
        raise ValueError("Base Q8 tensor names/shapes do not match.")
    transformer.load_weights(list(weights.items()), strict=True)
    transformer.set_float32(False)
    del expected, weights
    vae = VAE()
    vae.decode_mode = VAEBlockDecoder.LOW_MEMORY
    raw = SafetensorsReader.read_directory(assets / "base/vae")
    mapped = WeightMapper.apply_mapping(raw, ZImageWeightMapping.get_vae_mapping(), num_blocks=4)
    vae.load_weights(tree_flatten(mapped), strict=True)
    del raw, mapped
    prompt = mx.load(str(embedding))["prompt_embeds"].astype(mx.bfloat16)
    mx.eval(transformer.parameters(), vae.parameters(), prompt)
    return transformer, vae, prompt, manifest


def load_controlnet(path, transformer, bits):
    import mlx.core as mx
    from mlx import nn
    from mlx.utils import tree_flatten
    from mflux.models.z_image.variants.controlnet.transformer_controlnet import (
        ZImageControlNet,
        ZImageControlNetConfig,
    )
    from mflux.models.z_image.weights.z_image_controlnet_weight_definition import (
        ZImageControlnetWeightDefinition,
    )
    from mflux.models.z_image.weights.z_image_controlnet_weight_mapping import (
        ZImageControlnetWeightMapping,
    )
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper

    raw = mx.load(str(path))
    layout = control_layout(raw)
    control = ZImageControlNet(ZImageControlNetConfig(**layout))
    flat_mapping = WeightMapper._build_flat_mapping(
        ZImageControlnetWeightMapping.get_controlnet_mapping(), 15, 30
    )
    if set(raw) - set(flat_mapping):
        raise ValueError(f"Unmapped adapter tensors: {sorted(set(raw) - set(flat_mapping))}")
    mapped = WeightMapper.apply_mapping(
        raw, ZImageControlnetWeightMapping.get_controlnet_mapping(), num_blocks=15
    )
    weights = dict(tree_flatten(mapped))
    expected = dict(tree_flatten(control.parameters()))
    if set(weights) != set(expected) or any(
        weights[k].shape != expected[k].shape for k in expected
    ):
        raise ValueError("Lite ControlNet tensor names/shapes mismatch; refusing partial loading.")
    control.load_weights(list(weights.items()), strict=True)
    if bits:
        nn.quantize(
            control,
            bits=bits,
            group_size=64,
            class_predicate=ZImageControlnetWeightDefinition.quantization_predicate,
        )
    mx.eval(control.parameters())
    del raw, mapped, weights, expected
    gc.collect()
    mx.clear_cache()
    # Attach shared Q8 base modules only AFTER quantizing the adapter, avoiding double quantization.
    control = ZImageControlNet.from_transformer(control, transformer)
    control.set_float32(False)
    return control, layout


def prepare_conditioning(vae, source, mask, use_controlnet):
    import mlx.core as mx
    import numpy as np
    from mflux.models.common.vae.vae_util import VAEUtil
    from mflux.models.z_image.latent_creator.z_image_latent_creator import ZImageLatentCreator
    from mflux.utils.image_util import ImageUtil

    size = source.width
    if source.size != (size, size) or mask.size != source.size:
        raise ValueError("Conditioning requires a square source and a matching mask.")
    image = ImageUtil.to_array(source)
    keep = mx.array((np.array(mask) < 128).astype(np.float32)).reshape(1, 1, size, size)
    # Zero in normalized [-1,1] image space is neutral midgray, not black RGB.
    encoded = VAEUtil.encode(vae, image * keep.astype(image.dtype) if use_controlnet else image)
    latent = ZImageLatentCreator.pack_latents(encoded, size, size)
    keep_small = keep[:, :, ::8, ::8].reshape(1, 1, size // 8, size // 8).astype(latent.dtype)
    context = (
        mx.concatenate([mx.zeros_like(latent), keep_small, latent], axis=0)
        if use_controlnet
        else None
    )
    if context is not None and context.shape != (33, 1, size // 8, size // 8):
        raise ValueError("Invalid inpainting context shape.")
    return latent, keep_small, context


def generate(request):
    import mlx.core as mx
    from PIL import Image, ImageChops
    from mflux.models.common.config import ModelConfig
    from mflux.models.common.config.config import Config
    from mflux.models.common.vae.vae_util import VAEUtil
    from mflux.models.z_image.latent_creator.z_image_latent_creator import ZImageLatentCreator
    from mflux.utils.image_util import ImageUtil

    if versions(("mflux", "mlx")) != {"mflux": "0.24.0", "mlx": "0.32.2"}:
        raise RuntimeError("Use the installed pinned mflux==0.24.0 and mlx==0.32.2 environment.")
    settings = request["settings"]
    job = request["job"]
    output = Path(request["output"])
    folder = output / job["id"]
    metrics = Metrics()
    started = time.monotonic()
    mx.set_cache_limit(256 * 1024**2)
    mx.reset_peak_memory()
    transformer, vae, prompt, manifest = base_model(
        Path(request["assets"]), output / "prompt.safetensors"
    )
    control = None
    layout = None
    if job["method"] == "controlnet":
        path = Path(request["weights"]) / ADAPTER["file"]
        if sha256(path) != ADAPTER["sha256"]:
            raise ValueError("Adapter checksum mismatch.")
        control, layout = load_controlnet(path, transformer, settings["control_bits"])
    source = Image.open(output / "source.png").convert("RGB")
    mask = Image.open(output / "mask.png").convert("L")
    size = settings["size"]
    encode_started = time.monotonic()
    latent, keep_small, context = prepare_conditioning(vae, source, mask, control is not None)
    mx.eval(latent, keep_small)
    if context is not None:
        mx.eval(context)
    encoding_seconds = time.monotonic() - encode_started
    config = Config(
        width=size,
        height=size,
        guidance=0.0,
        scheduler="linear",
        model_config=ModelConfig.z_image_turbo(),
        num_inference_steps=settings["steps"],
    )
    noise = ZImageLatentCreator.create_noise(job["seed"], size, size)
    latents = noise
    mx.eval(latents)
    gc.collect()
    mx.clear_cache()
    load_seconds = time.monotonic() - started
    inference_started = time.monotonic()
    for t in config.time_steps:
        residuals = (
            control(
                x=latents,
                t=t,
                sigmas=config.scheduler.sigmas,
                cap_feats=prompt,
                control_context=context,
                conditioning_scale=job["control_scale"],
            )
            if control
            else None
        )
        prediction = transformer(
            timestep=t,
            x=latents,
            cap_feats=prompt,
            sigmas=config.scheduler.sigmas,
            **({"controlnet_block_samples": residuals} if residuals is not None else {}),
        )
        latents = config.scheduler.step(noise=prediction, timestep=t, latents=latents)
        if control is None:
            sigma = config.scheduler.sigmas[t + 1]
            latents = (1 - keep_small) * latents + keep_small * (
                (1 - sigma) * latent + sigma * noise
            )
        mx.eval(latents)
        if not bool(mx.all(mx.isfinite(latents)).item()):
            raise RuntimeError("Non-finite latents; experiment failed.")
        print(
            f"Step {t + 1}/{settings['steps']}: {time.monotonic() - inference_started:.1f}s",
            flush=True,
        )
    inference_seconds = time.monotonic() - inference_started
    # Free transformer/adapter before VAE decoding to reduce unified-memory pressure.
    del transformer, control, residuals, prediction, context, prompt
    gc.collect()
    mx.clear_cache()
    decode_started = time.monotonic()
    raw = ImageUtil.to_pil(
        VAEUtil.decode(vae, ZImageLatentCreator.unpack_latents(latents, size, size))
    )
    raw = raw.convert("RGB")
    raw.save(folder / "raw.png")
    final = Image.composite(raw, source, mask)
    final.save(folder / "image.png")
    protected = Image.composite(
        Image.new("RGB", source.size), ImageChops.difference(source, final), mask
    )
    if protected.getbbox() is not None:
        raise RuntimeError("Protected pixels changed.")
    report = {
        "method": job["method"],
        "seed": job["seed"],
        "scale": job["control_scale"],
        "layout": layout,
        "context_channels": "zeros[16], keep_mask[1], masked_source_latents[16]"
        if layout
        else None,
        "adapter_bits": settings["control_bits"] if layout else None,
        "source_recipe": manifest["recipe"],
        "timing": {
            "load_and_conditioning_seconds": load_seconds,
            "vae_encoding_seconds_included_in_load": encoding_seconds,
            "inference_seconds": inference_seconds,
            "decode_and_save_seconds": time.monotonic() - decode_started,
            "worker_seconds": time.monotonic() - started,
        },
        "memory": {**metrics.finish(), "mlx_peak_bytes": mx.get_peak_memory()},
        "outside_mask_max_difference": 0,
        "packages": versions(("mflux", "mlx", "numpy", "psutil")),
    }
    write_json(folder / "report.json", report)
    print(json.dumps(report), flush=True)


def main(request):
    phase = request["phase"]
    os.environ.update(
        HF_HUB_OFFLINE="0" if phase == "download" else "1",
        TRANSFORMERS_OFFLINE="0" if phase == "download" else "1",
        HF_HUB_DISABLE_TELEMETRY="1",
    )
    if phase == "download":
        download(request)
    elif phase == "inputs":
        inputs(request)
    elif phase in {"encode", "generate"}:
        from filelock import FileLock, Timeout

        lock = Path(request["assets"]).parents[1] / ".worker.lock"
        try:
            with FileLock(lock, timeout=0):
                (encode if phase == "encode" else generate)(request)
        except Timeout as exc:
            raise RuntimeError(
                "The application's image worker is busy. Finish that job, then resume this experiment with --output."
            ) from exc
    else:
        raise ValueError("Unknown experiment stage.")


if __name__ == "__main__":
    main(json.loads(sys.stdin.read()))

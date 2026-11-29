#!/usr/bin/env python3
"""Offline quality diagnostic: shared noise, conditioning, FP32 Euler and VAE.

Uses existing Diffusers and MFLUX benchmark runtimes. MLX Q8 requantization and
numerical kernels remain different. This is not a speed benchmark.
"""

import argparse
import hashlib
import html
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def worker(a):
    import torch
    from diffusers import (
        AutoencoderKL,
        FlowMatchEulerDiscreteScheduler,
        GGUFQuantizationConfig,
        ZImagePipeline,
        ZImageTransformer2DModel,
    )
    from safetensors.torch import load_file, save_file

    base = a.bundle / "base"
    ref = json.loads((a.reference / "benchmark.json").read_text())
    size, steps = a.size, a.steps
    if a.phase == "prepare":
        scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(
            str(base / "scheduler"), local_files_only=True
        )
        raw = torch.linspace(1.0, 1 / steps, steps, dtype=torch.float32)
        scheduler.set_timesteps(sigmas=raw.tolist(), device="cpu")
        tensors = {
            "initial_noise": torch.randn(
                (1, 16, size // 8, size // 8),
                generator=torch.Generator("cpu").manual_seed(ref["seed"]),
                dtype=torch.float32,
            ),
            "raw_sigmas": raw,
            "sigmas": scheduler.sigmas,
            "model_timesteps": (1000 - scheduler.timesteps) / 1000,
            "dt": scheduler.sigmas[1:] - scheduler.sigmas[:-1],
        }
        path = a.output / "controls.safetensors"
        save_file(tensors, str(path))
        write_json(
            a.output / "controls.json",
            {
                "size": size,
                "steps": steps,
                "seed": ref["seed"],
                "reference": str(a.reference),
                "noise_layout": "NCHW float32",
                "scheduler_config": dict(scheduler.config),
                "sigmas": tensors["sigmas"].tolist(),
                "model_timesteps": tensors["model_timesteps"].tolist(),
                "controls_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "prompt_sha256": hashlib.sha256(
                    (a.reference / "prompt.safetensors").read_bytes()
                ).hexdigest(),
            },
        )
        print("Saved shared FP32 noise and exact schedule.", flush=True)
        return
    controls = load_file(str(a.output / "controls.safetensors"))
    if a.phase == "diffusers":
        from diffusers.models.model_loading_utils import load_gguf_checkpoint

        started = time.monotonic()
        checkpoint = load_gguf_checkpoint(
            str(a.bundle / "transformer-gguf/z_image_nsfw_v2-Q8_0.gguf")
        )
        for name in ("cap_pad_token", "x_pad_token"):
            if checkpoint[name].ndim == 1:
                checkpoint[name] = checkpoint[name].unsqueeze(0)
        model = ZImageTransformer2DModel.from_single_file(
            checkpoint,
            config=str(base),
            subfolder="transformer",
            local_files_only=True,
            quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
            dtype=torch.bfloat16,
            device_map={"": "mps"},
        )
        model.to("mps")
        del checkpoint
        import gc

        gc.collect()
        scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(
            str(base / "scheduler"), local_files_only=True
        )
        pipe = ZImagePipeline(
            scheduler=scheduler, vae=None, transformer=model, text_encoder=None, tokenizer=None
        )
        if pipe.vae_scale_factor != 8:
            raise RuntimeError("Unexpected latent downsampling factor.")
        prompt = load_file(str(a.reference / "prompt.safetensors"))["prompt_embeds"].to(
            "mps", dtype=torch.bfloat16
        )
        folder = a.output / "diffusers"
        save_file({"latents": controls["initial_noise"]}, str(folder / "step-00.safetensors"))
        load_seconds = time.monotonic() - started
        started = time.monotonic()

        def progress(pipeline, step, timestep, kwargs):
            torch.testing.assert_close(
                pipeline.scheduler.sigmas.cpu(), controls["sigmas"], rtol=0, atol=0
            )
            torch.testing.assert_close(
                ((1000 - timestep) / 1000).cpu().reshape(1),
                controls["model_timesteps"][step : step + 1],
                rtol=0,
                atol=0,
            )
            latent = kwargs["latents"].detach().float().cpu().contiguous()
            if not torch.isfinite(latent).all():
                raise RuntimeError("Non-finite Diffusers latents.")
            save_file({"latents": latent}, str(folder / f"step-{step + 1:02d}.safetensors"))
            print(
                f"Matched Diffusers step {step + 1}/{steps}: {time.monotonic() - started:.1f}s",
                flush=True,
            )
            return kwargs

        with torch.inference_mode():
            pipe(
                prompt_embeds=[prompt],
                height=size,
                width=size,
                num_inference_steps=steps,
                sigmas=controls["raw_sigmas"].tolist(),
                guidance_scale=0.0,
                latents=controls["initial_noise"].to("mps"),
                output_type="latent",
                callback_on_step_end=progress,
            )
        write_json(
            folder / "benchmark.json",
            {
                "engine": "diffusers-controlled",
                "load_seconds": load_seconds,
                "denoise_seconds": time.monotonic() - started,
            },
        )
        return
    if a.phase == "decode":
        vae = AutoencoderKL.from_pretrained(
            str(base / "vae"), dtype=torch.float32, local_files_only=True
        ).to("mps")
        vae.enable_slicing()
        vae.enable_tiling()
        from diffusers.image_processor import VaeImageProcessor

        processor = VaeImageProcessor(vae_scale_factor=8)
        for engine in ("diffusers", "mlx"):
            latent = load_file(str(a.output / engine / f"step-{steps:02d}.safetensors"))[
                "latents"
            ].to("mps")
            with torch.inference_mode():
                decoded = vae.decode(
                    latent / vae.config.scaling_factor + vae.config.shift_factor, return_dict=False
                )[0]
            processor.postprocess(decoded, output_type="pil")[0].save(
                a.output / engine / "image.png"
            )
        rows = []
        for step in range(steps + 1):
            x = (
                load_file(str(a.output / "diffusers" / f"step-{step:02d}.safetensors"))["latents"]
                .double()
                .flatten()
            )
            y = (
                load_file(str(a.output / "mlx" / f"step-{step:02d}.safetensors"))["latents"]
                .double()
                .flatten()
            )
            rows.append(
                {
                    "step": step,
                    "rmse": (x - y).square().mean().sqrt().item(),
                    "relative_rmse": ((x - y).norm() / x.norm()).item(),
                    "cosine": torch.nn.functional.cosine_similarity(x, y, dim=0).item(),
                }
            )
        if rows[0]["rmse"] != 0:
            raise RuntimeError("Initial noise was not identical.")
        import numpy as np
        from PIL import Image

        x = np.asarray(Image.open(a.reference / "image.png").convert("RGB")).astype(float)
        y = np.asarray(Image.open(a.output / "diffusers/image.png").convert("RGB")).astype(float)
        mae = float(np.abs(x - y).mean()) if x.shape == y.shape else None
        write_json(
            a.output / "comparison.json",
            {
                "latent_comparison": rows,
                "diffusers_reference_pixel_mae_0_255": mae,
                "limitations": "MLX Q8 requantization and kernels still differ. Explicit FP32 Euler diagnostic, not a default optimized speed benchmark.",
            },
        )
        shutil.copy2(a.reference / "image.png", a.output / "earlier-diffusers.png")
        previous = a.bundle.parent / "mflux-z-image/results/portrait-768-first/image.png"
        cards = [
            ("diffusers/image.png", "Matched Diffusers"),
            ("mlx/image.png", "Matched MLX"),
            ("earlier-diffusers.png", "Earlier Diffusers"),
        ]
        previous_report = previous.with_name("benchmark.json")
        previous_settings = (
            json.loads(previous_report.read_text()) if previous_report.is_file() else {}
        )
        if (
            previous.exists()
            and previous_settings.get("prompt") == ref["prompt"]
            and previous_settings.get("size") == size
            and previous_settings.get("steps") == steps
            and previous_settings.get("seed") == ref["seed"]
        ):
            shutil.copy2(previous, a.output / "earlier-mlx.png")
            cards.append(("earlier-mlx.png", "Earlier MLX (different noise)"))
        gallery = "".join(
            f'<figure><a href="{p}"><img src="{p}"></a><figcaption>{label}</figcaption></figure>'
            for p, label in cards
        )
        table = "".join(
            f"<tr><td>{r['step']}</td><td>{r['relative_rmse']:.5f}</td><td>{r['cosine']:.6f}</td></tr>"
            for r in rows
        )
        (a.output / "index.html").write_text(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            "<title>Matched noise comparison</title><style>body{background:#18181b;color:#eee;font:16px system-ui;margin:24px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}figure{margin:0}img{width:100%}td,th{padding:8px;text-align:left}@media(max-width:700px){.grid{grid-template-columns:1fr}}</style>"
            f"<h1>Matched noise and schedule: {size}×{size}</h1><p>{html.escape(ref['prompt'])}</p>"
            "<p>Identical FP32 initial noise, saved Quanto prompt embeddings, sigma schedule, model timesteps and FP32 Euler updates. Both decoded with the same Diffusers FP32 VAE.</p>"
            "<p>Remaining differences: GGUF-to-MLX Q8 requantization and numerical kernels. Quality diagnostic, not a speed benchmark.</p>"
            f'<p>Controlled Diffusers vs earlier reference pixel MAE: {mae} / 255.</p><div class="grid">{gallery}</div>'
            f"<h2>Latent divergence</h2><table><tr><th>Step</th><th>Relative RMSE</th><th>Cosine</th></tr>{table}</table>"
        )
        print(json.dumps({"reference_pixel_mae": mae, "final_latents": rows[-1]}), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    p.add_argument("--reference", type=Path)
    p.add_argument("--suite", help="Find a saved Diffusers reference for a built-in JSON suite")
    p.add_argument("--case", help="Case ID when the selected suite has several prompts")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--output", type=Path)
    p.add_argument("--size", type=int, choices=(256, 512, 768, 1024))
    p.add_argument("--steps", type=int, choices=range(1, 51), default=9, metavar="1-50")
    p.add_argument("--phase", choices=("prepare", "diffusers", "decode"), help=argparse.SUPPRESS)
    a = p.parse_args()
    a.bundle = a.bundle.expanduser().resolve()
    if a.suite and a.reference:
        p.error("Choose --suite or --reference, not both.")
    suite = (
        json.loads((Path(__file__).with_name("suites") / (a.suite + ".json")).read_text())
        if a.suite
        else None
    )
    a.size = a.size or (suite.get("default_size", 768) if suite else 768)
    if suite:
        cases = [c for c in suite["cases"] if not a.case or c["id"] == a.case]
        if len(cases) != 1:
            p.error("Select exactly one prompt using --case.")
        matches = []
        for report in (a.bundle / "results").rglob("benchmark.json"):
            metadata = json.loads(report.read_text())
            if (
                metadata.get("prompt") == cases[0]["prompt"]
                and metadata.get("size") == a.size
                and metadata.get("seed") == a.seed
                and metadata.get("scheduler_steps") == a.steps
                and (report.parent / "prompt.safetensors").is_file()
                and (report.parent / "image.png").is_file()
            ):
                matches.append(report.parent)
        if not matches:
            p.error(
                "No matching saved Diffusers reference. Run run_suite.py --engine diffusers with this suite/seed/size first."
            )
        a.reference = max(matches, key=lambda path: path.stat().st_mtime)
    if a.reference is None:
        candidates = sorted((a.bundle / "results").glob("portrait-resolutions-*/portrait-768"))
        if not candidates:
            p.error("Provide --reference or --suite for an existing Diffusers result.")
        a.reference = candidates[-1]
    a.reference = a.reference.expanduser().resolve()
    a.output = (
        (
            a.output
            or a.bundle.parent / "mflux-z-image/results" / time.strftime("matched-%Y%m%d-%H%M%S")
        )
        .expanduser()
        .resolve()
    )
    if a.dry_run:
        print(
            f"Reference: {a.reference}\nSize: {a.size}; steps: {a.steps}\nOutput: {a.output}\nShared noise → Diffusers → MLX → shared VAE → gallery. No models loaded."
        )
        return
    a.output.mkdir(parents=True, exist_ok=True)
    for engine in ("diffusers", "mlx"):
        (a.output / engine).mkdir(exist_ok=True)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    if a.phase:
        worker(a)
        return
    python = a.bundle / ".generation-runtime/bin/python"
    mlx_python = a.bundle.parent / "mflux-z-image/runtime/bin/python"
    common = [
        "--bundle",
        str(a.bundle),
        "--reference",
        str(a.reference),
        "--size",
        str(a.size),
        "--steps",
        str(a.steps),
    ]
    commands = [
        [
            str(python),
            "-I",
            str(Path(__file__).resolve()),
            "--phase",
            phase,
            "--output",
            str(a.output),
            *common,
        ]
        for phase in ("prepare", "diffusers")
    ]
    commands.append(
        [
            str(mlx_python),
            "-I",
            str(Path(__file__).with_name("benchmark_mlx.py")),
            "--worker",
            "generate",
            "--output",
            str(a.output / "mlx"),
            "--controls",
            str(a.output),
            *common,
        ]
    )
    commands.append(
        [
            str(python),
            "-I",
            str(Path(__file__).resolve()),
            "--phase",
            "decode",
            "--output",
            str(a.output),
            *common,
        ]
    )
    print(f"Controlled comparison: {a.output}", flush=True)
    for index, command in enumerate(commands):
        log = a.output / f"phase-{index + 1}.log"
        print(f"Running phase {index + 1}/4; log: {log}", flush=True)
        with log.open("w") as stream:
            child = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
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
        if child.returncode:
            raise RuntimeError(f"Phase {index + 1} exited {child.returncode}; see {log}")
    print(f"Gallery: {a.output / 'index.html'}", flush=True)


if __name__ == "__main__":
    main()

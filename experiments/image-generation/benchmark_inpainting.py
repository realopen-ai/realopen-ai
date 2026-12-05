#!/usr/bin/env python3
"""Compare masked blending with genuine 33-channel ControlNet inpainting on MLX.

Uses the installed NSFW Q8 transformer + Quanto INT8 encoder without changing
production assets. Download only the pinned ~2.02 GB Lite ControlNet checkpoint.
Run --dry-run to inspect inputs and the complete plan without downloads or GPU work.
"""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import signal
import subprocess
import time

PROJECT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ADAPTER = {
    "repo": "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1",
    "revision": "5155fc56d17821007d6f62ac192c09e0f0e72016",
    "file": "Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors",
    "sha256": "3ea098db9bd145be525c7e2366920b6d76c5ffd46b3d7aa8169bbc943fdaee35",
    "bytes": 2016627488,
}
REFERENCE = "https://github.com/aigc-apps/VideoX-Fun/blob/98fffa929bb373edcbfa3620e9aa05cd65a53103/videox_fun/pipeline/pipeline_z_image_control.py"
PROMPT = 'A realistic Coca-Cola bottle filled with dark cola, with a red cap and a red label displaying "Coca-Cola" in white script. Keep the bottle in the same position, at the same angle and approximate size as the original. Match the surrounding lighting, reflections, perspective, and shadows.'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(4 * 1024**2):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    temporary = Path(path).with_suffix(".part")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def resolve_source(generation, source, mask):
    if (source is None) != (mask is None):
        raise ValueError("Supply both --source and --mask.")
    if source is not None:
        if generation:
            raise ValueError("Choose --generation OR --source/--mask.")
        return source.expanduser().resolve(), mask.expanduser().resolve()
    folder = PROJECT / "data/image-generations"
    if generation and generation != "latest":
        from uuid import UUID

        folder = folder / str(UUID(generation))
    else:
        choices = [
            p
            for p in folder.glob("*")
            if (p / "source.png").is_file() and (p / "mask.png").is_file()
        ]
        if not choices:
            raise ValueError("No saved inpainting inputs found. Use --source and --mask.")
        folder = max(choices, key=lambda p: (p / "source.png").stat().st_mtime_ns)
    return folder / "source.png", folder / "mask.png"


def control_layout(keys):
    """Lite has 3 main + 2 refiner blocks, feeding base blocks 0, 10 and 20."""
    groups = []
    for prefix in ("control_layers.", "control_noise_refiner."):
        indices = sorted({int(k.split(".")[1]) for k in keys if k.startswith(prefix)})
        if indices != list(range(len(indices))):
            raise ValueError("Noncontiguous adapter blocks.")
        groups.append(indices)
    if len(groups[0]) != 3 or len(groups[1]) != 2:
        raise ValueError("This experiment requires the pinned Lite 3+2 architecture.")
    return {
        "control_layers_places": [0, 10, 20],
        "control_refiner_layers_places": [0, 1],
        "control_in_dim": 33,
    }


def job_plan(seeds, scales):
    jobs = []
    for seed in seeds:
        jobs.append({"id": f"blend-{seed}", "method": "blend", "seed": seed, "control_scale": 0.0})
        for scale in scales:
            jobs.append(
                {
                    "id": f"control-{seed}-{scale:g}",
                    "method": "controlnet",
                    "seed": seed,
                    "control_scale": scale,
                }
            )
    return jobs


def run_stage(python, payload, log, timeout):
    print(f"[{payload['phase']}] Log: {log}", flush=True)
    with log.open("ab") as output:
        process = subprocess.Popen(
            [str(python), "-I", str(HERE / "_inpainting_worker.py")],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            process.communicate(json.dumps(payload).encode(), timeout=timeout)
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            raise
    if process.returncode:
        tail = log.read_text(errors="replace")[-5000:]
        raise RuntimeError(f"Stage failed (completed results retained). {log}\n{tail}")


def gallery(output, settings):
    cards = []
    reports = []
    for job in settings["jobs"]:
        folder = output / job["id"]
        if (folder / "report.json").exists():
            reports.append({"id": job["id"], **json.loads((folder / "report.json").read_text())})
        if (folder / "image.png").exists():
            media = f'<a href="{job["id"]}/image.png"><img src="{job["id"]}/image.png" loading="lazy"></a><a href="{job["id"]}/raw.png">Raw prediction before compositing</a>'
        else:
            media = "<p>Pending or failed; see this case’s log.</p>"
        summary = ""
        if (folder / "report.json").exists():
            report = json.loads((folder / "report.json").read_text())
            timing = report["timing"]
            memory = report["memory"]
            summary = (
                f"<p>Load/conditioning: {timing['load_and_conditioning_seconds']:.1f}s · "
                f"inference: {timing['inference_seconds']:.1f}s · "
                f"RSS peak: {memory['peak_rss_bytes'] / 1024**3:.2f} GiB · "
                f"MLX peak: {memory['mlx_peak_bytes'] / 1024**3:.2f} GiB (overlaps RSS).</p>"
            )
        cards.append(f"<article><h2>{html.escape(job['id'])}</h2>{media}{summary}</article>")
    write_json(
        output / "report.json",
        {
            "settings": settings,
            "completed": len(reports),
            "results": reports,
            "quality": "Manual review required. Pixel preservation is not a quality score.",
            "memory_note": "RSS and Metal peak overlap; do not add them. Encoder and inference are separate processes.",
        },
    )
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>ControlNet inpainting experiment</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:2rem}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem}img{width:100%}article{background:#222;padding:1rem}a{color:#9cf}p{max-width:80ch}</style><h1>NSFW Q8 + ControlNet Lite: inpainting</h1><p>Review complete object shape, missing parts, opacity, label, boundary seams, and protected background. This product case does not establish adult-content quality.</p><p>'
        + html.escape(settings["prompt"])
        + '</p><main><article><h2>Source</h2><img src="source.png"></article><article><h2>White edits / black preserves</h2><img src="mask.png"></article>'
        + "".join(cards)
        + "</main><p>Record scores in review.csv. Reports include load/inference timings, RSS, Metal peak and exact checkpoint hashes.</p>"
    )
    review = output / "review.csv"
    if not review.exists():
        review.write_text(
            "case,complete_object_0_5,instruction_fidelity_0_5,boundary_0_5,appearance_0_5,notes\n"
            + "".join(job["id"] + ",,,,,\n" for job in settings["jobs"])
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--generation",
        help="Saved generation UUID, or latest (default). Reuses its source/mask, not its output.",
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--mask", type=Path)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--assets", type=Path, help="Installed apple/models directory (read only).")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--size", type=int, choices=(256, 512, 768), default=512)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--scales", type=float, nargs="+", default=[0.65, 0.9])
    parser.add_argument(
        "--control-bits",
        type=int,
        choices=(0, 8),
        default=8,
        help="8 = quantize adapter in memory before attaching shared base weights; 0 = BF16.",
    )
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--timeout", type=int, default=1200, help="Per inference process timeout, seconds."
    )
    args = parser.parse_args()
    try:
        if not 1 <= args.steps <= 20 or args.timeout < 1:
            raise ValueError("Choose 1–20 steps and a positive timeout.")
        if len(set(args.seeds)) != len(args.seeds) or any(not 0 <= s < 2**32 for s in args.seeds):
            raise ValueError("Seeds must be unique integers in 0..2**32-1.")
        import math

        if len(set(args.scales)) != len(args.scales) or any(
            not math.isfinite(s) or not 0 < s <= 1.5 for s in args.scales
        ):
            raise ValueError("Choose unique finite control scales in (0,1.5].")
        assets = args.assets
        if assets is None:
            choices = list((PROJECT / "data/image-generation").glob("*/apple/models"))
            if len(choices) != 1:
                raise ValueError("Select the installed --assets directory explicitly.")
            assets = choices[0]
        assets = assets.expanduser().resolve()
        encoder = assets.parent / "encoder/bin/python"
        mlx = assets.parent / "mlx/bin/python"
        for path in (
            encoder,
            mlx,
            assets / "transformer-mlx-q8/conversion.json",
            assets / "text-encoder-quanto-int8",
            assets / "base/vae",
        ):
            if not path.exists():
                raise ValueError(
                    f"Missing installed asset/runtime: {path}. Complete image-model setup first."
                )
        weights = PROJECT / "data/model-tests/z-image-controlnet-inpaint/weights"
        if args.download_only:
            if args.dry_run:
                print(json.dumps({"adapter": ADAPTER, "weights": str(weights)}, indent=2))
                return
            weights.mkdir(parents=True, exist_ok=True)
            run_stage(
                mlx, {"phase": "download", "weights": str(weights)}, weights / "download.log", 3600
            )
            print(f"Adapter verified: {weights / ADAPTER['file']}")
            return
        source, mask = resolve_source(args.generation, args.source, args.mask)
        for path in (source, mask):
            if not path.is_file():
                raise ValueError(f"Missing input: {path}")
            if path.stat().st_size > 20 * 1024**2:
                raise ValueError("Inputs must be under 20 MiB.")
        prompt = args.prompt_file.read_text().strip() if args.prompt_file else args.prompt.strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("Use a prompt of 1–4000 characters.")
        settings = {
            "version": 1,
            "base": "NSFW v2 MLX affine Q8 converted from GGUF Q8_0",
            "adapter": ADAPTER,
            "conditioning_reference": REFERENCE,
            "source_sha256": sha256(source),
            "mask_sha256": sha256(mask),
            "prompt": prompt,
            "size": args.size,
            "steps": args.steps,
            "control_bits": args.control_bits,
            "jobs": job_plan(args.seeds, args.scales),
            "base_manifest_sha256": sha256(assets / "transformer-mlx-q8/conversion.json"),
            "vae_sha256": {
                str(p.relative_to(assets / "base/vae")): sha256(p)
                for p in sorted((assets / "base/vae").rglob("*.safetensors"))
            },
            "encoder_manifest_sha256": sha256(assets / "text-encoder-quanto-int8/conversion.json"),
            "worker_sha256": sha256(HERE / "_inpainting_worker.py"),
            "encoder_worker_sha256": sha256(PROJECT / "backend/app/services/images/apple_image_worker.py"),
        }
        if args.dry_run:
            print(
                json.dumps(
                    {**settings, "source": str(source), "mask": str(mask), "assets": str(assets)},
                    indent=2,
                )
            )
            return
        output = (
            (
                args.output
                or PROJECT
                / "data/model-tests/z-image-controlnet-inpaint/results"
                / time.strftime("%Y%m%d-%H%M%S")
            )
            .expanduser()
            .resolve()
        )
        if output.is_relative_to(assets) or any(
            path in {output / "source.png", output / "mask.png"} for path in (source, mask)
        ):
            raise ValueError(
                "Choose an output folder outside the installed assets and original input files."
            )
        output.mkdir(parents=True, exist_ok=True)
        if (output / "experiment.json").exists() and json.loads(
            (output / "experiment.json").read_text()
        ) != settings:
            raise ValueError(
                "Output has different inputs/settings/code. Choose a new --output directory."
            )
        write_json(output / "experiment.json", settings)
        print(
            f"Results: {output}\nPinned adapter download: {ADAPTER['bytes'] / 1e9:.2f} GB if not already present. Production models are unchanged.",
            flush=True,
        )
        weights.mkdir(parents=True, exist_ok=True)
        base = {
            "assets": str(assets),
            "output": str(output),
            "settings": settings,
            "weights": str(weights),
        }
        run_stage(
            mlx,
            {**base, "phase": "inputs", "source": str(source), "mask": str(mask)},
            output / "inputs.log",
            120,
        )
        gallery(output, settings)
        run_stage(
            mlx, {"phase": "download", "weights": str(weights)}, output / "download.log", 3600
        )
        if not (output / "prompt.safetensors").exists():
            run_stage(encoder, {**base, "phase": "encode"}, output / "encoder.log", 600)
        try:
            for job in settings["jobs"]:
                folder = output / job["id"]
                folder.mkdir(exist_ok=True)
                if (folder / "report.json").exists() and (folder / "image.png").exists():
                    continue
                run_stage(
                    mlx,
                    {**base, "phase": "generate", "job": job},
                    folder / "generation.log",
                    args.timeout,
                )
                gallery(output, settings)
        finally:
            gallery(output, settings)
        print(f"Gallery: {output / 'index.html'}\nReview: {output / 'review.csv'}", flush=True)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

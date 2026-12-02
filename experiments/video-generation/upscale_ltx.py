#!/usr/bin/env python3
"""Guarded LTX latent upscaler/refinement benchmark against Lanczos scaling."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from benchmark_ltx import (
    CHECKPOINT,
    MODEL,
    MODEL_REV,
    PROJECT,
    SOURCE_REV,
    run,
    run_guarded,
    write,
)
from chain_ltx import ffmpeg_path
from experiment_config import COMPATIBILITY_PROFILE
from quality_cases import CASES

UPSCALER = "ltxv-spatial-upscaler-0.9.8.safetensors"
PROFILE = "ltx-spatial-upscale-bf16-v1"
FIRST_PASS = [1.0, 0.9937, 0.9875, 0.9812, 0.975, 0.9094, 0.725]
SECOND_PASS = [0.9094, 0.725, 0.4219]


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def prepare(root):
    path = root / "models" / UPSCALER
    if not path.is_file():
        print(
            "Downloading the pinned spatial upscaler (approximately 505 MB)...",
            flush=True,
        )
        subprocess.run(
            [
                str(root / "runtime/bin/python"),
                "-c",
                "from huggingface_hub import hf_hub_download; import sys; hf_hub_download(repo_id=sys.argv[1],revision=sys.argv[2],filename=sys.argv[3],local_dir=sys.argv[4])",
                MODEL,
                MODEL_REV,
                UPSCALER,
                str(root / "models"),
            ],
            check=True,
        )
    return path


def worker(args):
    import resource

    import imageio.v2 as io
    import mlx.core as mx
    import numpy as np
    from latent_upscaler import upscale_normalized
    from low_memory import LowMemoryPipeline, release
    from PIL import Image, ImageOps
    from regression_preview import save_preview
    from upscale_pipeline import decode_latents, refine_latents

    revision = subprocess.check_output(
        ["git", "-C", str(args.root / "source"), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != SOURCE_REV:
        raise RuntimeError("Pinned MLX source revision changed")
    mx.set_memory_limit(10 * 1024**3)
    mx.set_cache_limit(256 * 1024**2)
    started = time.monotonic()
    phases = {}

    def measure(name, operation, *values):
        mx.reset_peak_memory()
        before = time.monotonic()
        value = operation(*values)
        mx.synchronize()
        phases[name] = {
            "seconds": time.monotonic() - before,
            "mlx_peak_bytes": mx.get_peak_memory(),
        }
        write(args.output / "phases.json", phases)
        return value

    pipe = LowMemoryPipeline(str(args.root / "models"), checkpoint=CHECKPOINT, bits=8)
    base = args.base
    base_result = json.loads((base / "result.json").read_text())
    if (
        base_result.get("compatibility_profile") != COMPATIBILITY_PROFILE
        or base_result.get("timesteps") != FIRST_PASS
        or base_result.get("conditioning_image_sha256") != digest(args.image)
        or base_result.get("normalized_latents_sha256")
        != digest(base / "latents.safetensors")
    ):
        raise RuntimeError("Base latent provenance does not match this experiment")
    decode_source = getattr(args, "decode_latents", None)
    if decode_source is not None:
        saved = mx.load(str(decode_source))
        if set(saved) != {"latents"}:
            raise ValueError("Invalid refined latent checkpoint")
        refined = saved.pop("latents")
        if refined.shape != (1, (args.frames - 1) // 8 + 1, 30, 48, 128):
            raise ValueError("Refined latent checkpoint has unexpected dimensions")
        del saved
        print("Reusing saved refined latents; running decoder/export only", flush=True)
        mx.save_safetensors(
            str(args.output / "latents.safetensors"), {"latents": refined}
        )
    else:
        saved = mx.load(str(base / "latents.safetensors"))
        if set(saved) != {"latents"}:
            raise ValueError("Invalid base latent checkpoint")
        latents = saved.pop("latents")
        if latents.shape != (1, (args.frames - 1) // 8 + 1, 15, 24, 128):
            raise ValueError("Unexpected base latent dimensions")
        high = measure(
            "latent_upscaler",
            upscale_normalized,
            pipe,
            latents,
            args.root / "models" / UPSCALER,
        )
        del latents, saved
        release()
        if high.shape != (1, (args.frames - 1) // 8 + 1, 30, 48, 128):
            raise ValueError("Unexpected upscaled latent dimensions")
        with Image.open(args.image) as image:
            pixels = np.array(
                ImageOps.fit(
                    image.convert("RGB"), (1536, 960), Image.Resampling.LANCZOS
                )
            )
        prefix = measure("conditioning_encoder", pipe._encode_image, pixels, 30, 48)
        del pixels
        ids, attention_mask = pipe.tokenizer.encode(args.prompt)
        text = measure("text_encoder", pipe.t5, ids, attention_mask)
        refined = measure(
            "refinement", refine_latents, pipe, high, prefix, text, attention_mask
        )
        del high, prefix, text, ids, attention_mask
        release()
        mx.save_safetensors(
            str(args.output / "latents.safetensors"), {"latents": refined}
        )
    decoded = measure("native_decoder", decode_latents, pipe, refined)
    del refined
    release()
    if decoded.shape != (1, args.frames, 960, 1536, 3):
        raise ValueError("Unexpected native decoded dimensions")
    conversion_started = time.monotonic()
    exported = np.empty((args.frames, 720, 1152, 3), dtype=np.uint8)
    for index in range(args.frames):
        frame = np.array(decoded[0, index].astype(mx.float32))
        native = Image.fromarray(
            (np.clip((frame + 1) / 2, 0, 1) * 255).astype(np.uint8)
        )
        if index == 0:
            native.save(args.output / "native-first.png")
        exported[index] = np.array(
            native.resize((1152, 720), Image.Resampling.BILINEAR)
        )
    del decoded
    release()
    io.mimwrite(
        args.output / "clip.mp4",
        exported,
        fps=24,
        codec="libx264",
        quality=None,
        output_params=["-crf", "18", "-threads", "1", "-pix_fmt", "yuv420p"],
    )
    save_preview(exported, args.output, "latent-refined-720p")
    Image.fromarray(exported[0]).save(args.output / "first.png")
    Image.fromarray(exported[-1]).save(args.output / "last.png")
    phases["export"] = {
        "seconds": time.monotonic() - conversion_started,
        "mlx_peak_bytes": mx.get_peak_memory(),
    }
    write(args.output / "phases.json", phases)
    write(
        args.output / "result.json",
        {
            "status": "complete",
            "profile": PROFILE,
            "compatibility_profile": COMPATIBILITY_PROFILE,
            "source_revision": SOURCE_REV,
            "model_revision": MODEL_REV,
            "upscaler_sha256": digest(args.root / "models" / UPSCALER),
            "upscaler_dtype": "bfloat16",
            "decoder_memory_profile": "nested-one-frame-convolution-v1",
            "decode_only_source_sha256": digest(decode_source)
            if decode_source
            else None,
            "base_latents_sha256": digest(base / "latents.safetensors"),
            "conditioning_image_sha256": digest(args.image),
            "prompt": args.prompt,
            "first_pass": FIRST_PASS,
            "second_pass": SECOND_PASS,
            "refinement_seed": 43,
            "decode_seed": 44,
            "frames": args.frames,
            "fps": 24,
            "base_size": [768, 480],
            "native_size": [1536, 960],
            "export_size": [1152, 720],
            "rope_mode": "upstream-fp32-prefix",
            "phases": phases,
            "export_seconds": time.monotonic() - conversion_started,
            "total_seconds": time.monotonic() - started,
            "mlx_peak_bytes": max(phase["mlx_peak_bytes"] for phase in phases.values()),
            "process_peak_rss_bytes": resource.getrusage(
                resource.RUSAGE_SELF
            ).ru_maxrss,
            "visual_review": "pending",
        },
    )


def render(output):
    import imageio.v2 as io
    from PIL import Image, ImageDraw

    paths = [
        output / "base/clip.mp4",
        output / "lanczos-720p.mp4",
        output / "refined/clip.mp4",
    ]
    sheet = Image.new("RGB", (1600, 675), "#151515")
    details = Image.new("RGB", (768, 3 * 280), "#151515")
    for row, (label, path) in enumerate(
        zip(["base", "Lanczos 720p", "latent refined 720p"], paths, strict=True)
    ):
        frames = io.mimread(path)
        indices = [0, 1, len(frames) // 3, 2 * len(frames) // 3, len(frames) - 1]
        draw = ImageDraw.Draw(sheet)
        for col, index in enumerate(indices):
            image = Image.fromarray(frames[index])
            image.thumbnail((320, 200))
            sheet.paste(image, (col * 320, row * 225 + 25))
            draw.text(
                (col * 320 + 5, row * 225 + 7), f"{label}: frame {index}", fill="white"
            )
        # Identical export coordinates reveal detail as well as refinement-induced motion.
        image = Image.fromarray(frames[len(frames) // 2]).resize(
            (1152, 720), Image.Resampling.LANCZOS
        )
        x, y = 576, 450
        if (
            json.loads((output / "experiment.json").read_text())["identity"]["case"]
            == "cat"
        ):
            x, y = 480, 210
        crop = image.crop((x - 192, y - 128, x + 192, y + 128))
        details.paste(
            crop.resize((768, 256), Image.Resampling.NEAREST), (0, row * 280 + 24)
        )
        ImageDraw.Draw(details).text(
            (5, row * 280 + 5), label + " (same crop coordinates)", fill="white"
        )
    sheet.save(output / "comparison.jpg", quality=92)
    details.save(output / "detail-crops.jpg", quality=95)


def experiment(args):
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError("Prepare the video benchmark runtime first")
    if args.output.exists() and not args.resume:
        raise FileExistsError(f"Output already exists: {args.output}")
    case = CASES[args.case]
    image = args.root / "inputs/quality-validation-v1" / case["image"]
    if not image.is_file():
        raise RuntimeError(f"Starting image is missing: {image}")
    upscaler = prepare(args.root)
    code = Path(__file__).resolve().parent
    identity = {
        "profile": PROFILE,
        "compatibility_profile": COMPATIBILITY_PROFILE,
        "case": args.case,
        "image_sha256": digest(image),
        "prompt": case["prompt"],
        "frames": args.frames,
        "first_pass": FIRST_PASS,
        "second_pass": SECOND_PASS,
        "upscaler_sha256": digest(upscaler),
        "model_revision": MODEL_REV,
        "source_revision": SOURCE_REV,
        "code_sha256": {
            name: digest(code / name)
            for name in (
                "upscale_ltx.py",
                "latent_upscaler.py",
                "upscale_pipeline.py",
                "low_memory.py",
                "compatibility.py",
                "benchmark_ltx.py",
                "experiment_config.py",
            )
        },
    }
    manifest = args.output / "experiment.json"
    if args.resume:
        report = json.loads(manifest.read_text())
        if report.get("identity") != identity:
            raise RuntimeError(
                "Resume inputs or implementation changed; use a fresh output"
            )
    else:
        args.output.mkdir(parents=True, exist_ok=False)
        report = {"status": "running", "identity": identity, "visual_review": "pending"}
    report["status"] = "running"
    write(manifest, report)

    def archive(path):
        if path.exists():
            attempt = 1
            while path.with_name(f"{path.name}-attempt-{attempt}").exists():
                attempt += 1
            path.rename(path.with_name(f"{path.name}-attempt-{attempt}"))

    try:
        base = args.output / "base"
        if "base_result" not in report:
            archive(base)
            print(
                "Base pass: 768x480, seven steps, saving normalized latents", flush=True
            )
            run(
                SimpleNamespace(
                    root=args.root,
                    output=base,
                    image=image,
                    prompt=case["prompt"],
                    width=768,
                    height=480,
                    frames=args.frames,
                    steps=8,
                    bits=8,
                    seed=42,
                    timesteps=FIRST_PASS,
                    save_latents=True,
                    save_frames=True,
                    conditioning_video=None,
                    conditioning_frames=1,
                )
            )
            report["base_result"] = json.loads((base / "result.json").read_text())
            write(manifest, report)
        if digest(base / "latents.safetensors") != report["base_result"].get(
            "normalized_latents_sha256"
        ):
            raise RuntimeError(
                "Base latent checkpoint changed or is missing provenance"
            )
        if json.loads((base / "result.json").read_text()) != report["base_result"]:
            raise RuntimeError("Base result metadata changed")
        raw_frames = base / "frames.rgb"
        if raw_frames.stat().st_size != args.frames * 768 * 480 * 3:
            raise RuntimeError("Invalid lossless RGB frame input")
        baseline = args.output / "lanczos-720p.mp4"
        if not baseline.exists():
            partial = args.output / "lanczos-720p.partial.mp4"
            partial.unlink(missing_ok=True)
            subprocess.run(
                [
                    str(ffmpeg_path(args.root)),
                    "-nostdin",
                    "-n",
                    "-loglevel",
                    "error",
                    "-f",
                    "rawvideo",
                    "-pixel_format",
                    "rgb24",
                    "-video_size",
                    "768x480",
                    "-framerate",
                    "24",
                    "-i",
                    str(raw_frames),
                    "-vf",
                    "scale=1152:720:flags=lanczos",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-threads",
                    "1",
                    "-pix_fmt",
                    "yuv420p",
                    str(partial),
                ],
                check=True,
            )
            partial.replace(baseline)
        refined = args.output / "refined"
        if "refined_result" not in report:
            archive(refined)
            refined.mkdir()
            command = [
                str(args.root / "runtime/bin/python"),
                "-u",
                str(Path(__file__).resolve()),
                "--worker",
                "--root",
                str(args.root),
                "--output",
                str(refined),
                "--base",
                str(base),
                "--image",
                str(image),
                "--prompt",
                case["prompt"],
                "--frames",
                str(args.frames),
            ]
            print("Upscale and refine at 1536x960, then export 1152x720", flush=True)
            run_guarded(args.root, refined, command)
            report["refined_result"] = json.loads((refined / "result.json").read_text())
            write(manifest, report)
        if (
            not (refined / "clip.mp4").is_file()
            or json.loads((refined / "result.json").read_text())
            != report["refined_result"]
        ):
            raise RuntimeError("Refined output is missing or has inconsistent metadata")
        subprocess.run(
            [
                str(args.root / "runtime/bin/python"),
                str(Path(__file__).resolve()),
                "--render",
                str(args.output),
            ],
            check=True,
        )
        report["status"] = "complete"
        write(manifest, report)
    except Exception:
        report["status"] = "failed"
        write(manifest, report)
        raise
    print(f"Results: {args.output}", flush=True)
    print(
        "Compare base/clip.mp4, lanczos-720p.mp4 and refined/clip.mp4; review comparison.jpg and detail-crops.jpg."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument("--case", choices=tuple(CASES), default="pendulum")
    parser.add_argument("--frames", type=int, default=25)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--base", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--decode-latents", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--image", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--prompt", help=argparse.SUPPRESS)
    parser.add_argument("--render", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.render:
        render(args.render)
        return 0
    if args.frames < 9 or (args.frames - 1) % 8:
        parser.error("Frame count must be 8k+1, at least 9")
    if args.resume and args.output is None:
        parser.error("--resume requires --output")
    if args.output is None:
        args.output = args.root / "upscaling" / datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        if args.worker:
            worker(args)
        else:
            experiment(args)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

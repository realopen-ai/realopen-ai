#!/usr/bin/env python3
"""Isolated LTX 2B experiment. Defaults to a metadata-only storage preflight."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from experiment_config import (
    COMPATIBILITY_PROFILE,
    DECODE_NOISE_SCALE,
    DECODE_TIMESTEP,
    REFERENCE_REV,
    checkpoint_timesteps,
)

PROJECT = Path(__file__).resolve().parents[2]
SOURCE = "https://github.com/baisampayans/ltx-mlx.git"
SOURCE_REV = "0d884df6c5f086915e4ffdab950d914757c306f2"
MODEL = "Lightricks/LTX-Video"
MODEL_REV = "8984fa25007f376c1a299016d0957a37a2f797bb"
CHECKPOINT = "ltxv-2b-0.9.8-distilled.safetensors"


GIB = 1024**3
PACKAGES = [
    "setuptools==80.9.0",
    "mlx==0.32.2",
    "numpy==2.4.6",
    "Pillow==13.0.0",
    "sentencepiece==0.2.1",
    "imageio==2.37.2",
    "imageio-ffmpeg==0.6.0",
    "psutil==7.2.2",
    "huggingface-hub==1.21.0",
]


def manifest():
    request = urllib.request.Request(
        f"https://huggingface.co/api/models/{MODEL}/revision/{MODEL_REV}?blobs=true",
        headers={"User-Agent": "RealOpenAI-LTX-experiment"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.load(response)
    return {
        f["rfilename"]: f["size"]
        for f in data["siblings"]
        if f["rfilename"] == CHECKPOINT
        or f["rfilename"].startswith(("text_encoder/", "tokenizer/"))
    }


def storage(root, files):
    ancestor = root.resolve()
    while not ancestor.exists():
        ancestor = ancestor.parent
    missing = sum(
        size
        for name, size in files.items()
        if not (root / "models" / name).is_file()
        or (root / "models" / name).stat().st_size != size
    )
    free = shutil.disk_usage(ancestor).free
    return {
        "model_bytes": sum(files.values()),
        "missing_bytes": missing,
        "free_bytes": free,
        "required_free_bytes": missing + 5 * GIB,
        "ready": free >= missing + 5 * GIB,
    }


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def prepare(root, files):
    if not storage(root, files)["ready"]:
        raise RuntimeError(
            "Insufficient disk space: need missing weights plus 5 GiB headroom."
        )
    python = root / "runtime/bin/python"
    if not python.exists():
        subprocess.run(
            [sys.executable, "-m", "venv", str(root / "runtime")], check=True
        )
    subprocess.run([str(python), "-m", "pip", "install", *PACKAGES], check=True)
    source = root / "source"
    if not source.exists():
        subprocess.run(["git", "clone", SOURCE, str(source)], check=True)
    subprocess.run(
        ["git", "-C", str(source), "checkout", "--detach", SOURCE_REV], check=True
    )
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-build-isolation",
            "-e",
            str(source),
        ],
        check=True,
    )
    code = "from huggingface_hub import snapshot_download; import sys; snapshot_download(repo_id=sys.argv[1], revision=sys.argv[2], local_dir=sys.argv[3], allow_patterns=sys.argv[4:])"
    subprocess.run(
        [str(python), "-c", code, MODEL, MODEL_REV, str(root / "models"), *files],
        check=True,
    )


def worker(args):
    import resource

    import imageio.v2 as imageio
    import mlx.core as mx
    import numpy as np
    from PIL import Image

    revision = subprocess.check_output(
        ["git", "-C", str(args.root / "source"), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != SOURCE_REV:
        raise RuntimeError(
            "Experiment source revision changed; run --prepare to restore the pinned runtime."
        )
    from low_memory import LowMemoryPipeline

    # Per-process limits only. Never change macOS's global GPU memory allowance.
    mx.set_memory_limit(10 * GIB)
    mx.set_cache_limit(256 * 1024**2)
    started = time.monotonic()
    arm = getattr(args, "diagnostic_arm", None)
    if arm:
        from regression_pipeline import RegressionPipeline

        pipe = RegressionPipeline(
            str(args.root / "models"), checkpoint=CHECKPOINT, bits=args.bits, arm=arm
        )
    else:
        pipe = LowMemoryPipeline(
            str(args.root / "models"), checkpoint=CHECKPOINT, bits=args.bits
        )
    mx.synchronize()
    loaded = time.monotonic()
    image = None
    if args.image:
        with Image.open(args.image) as source:
            image = np.array(source.convert("RGB"))
    video = None
    video_source_frames = None
    if args.conditioning_video:
        from video_conditioning import read_video_tail

        video, video_source_frames = read_video_tail(
            args.conditioning_video, args.conditioning_frames, args.width, args.height
        )
    generation_options = {}
    if getattr(args, "timesteps", None):
        generation_options["timesteps"] = args.timesteps
    if getattr(args, "save_latents", False):
        generation_options["latent_output"] = args.output / "latents.safetensors"
    frames = pipe.generate(
        args.prompt,
        height=args.height,
        width=args.width,
        num_frames=args.frames,
        num_steps=args.steps,
        seed=args.seed,
        image=image,
        video=video,
        **generation_options,
    )
    mx.synchronize()
    generated = time.monotonic()
    if getattr(args, "save_frames", False):
        frames.tofile(args.output / "frames.rgb")
    imageio.mimwrite(args.output / "clip.mp4", frames, fps=24, codec="libx264")
    from regression_preview import save_preview

    save_preview(frames, args.output, arm or args.output.name)
    Image.fromarray(frames[0]).save(args.output / "first.png")
    Image.fromarray(frames[-1]).save(args.output / "last.png")
    write(
        args.output / "result.json",
        {
            "status": "complete",
            "source_revision": SOURCE_REV,
            "model_revision": MODEL_REV,
            "memory_profile": f"streamed-affine-q{args.bits}-v4",
            "compatibility_profile": COMPATIBILITY_PROFILE,
            "reference_revision": REFERENCE_REV,
            "rope_mode": "upstream-fp32-prefix",
            "timesteps": getattr(args, "timesteps", None)
            or checkpoint_timesteps(args.steps),
            "decode_timestep": DECODE_TIMESTEP,
            "decode_noise_scale": DECODE_NOISE_SCALE,
            "sampling_mode": "single-stage; no spatial upscaler",
            "text_encoder_bits": args.bits,
            "transformer_bits": args.bits,
            "vae_linear_bits": 4,
            "vae_conv_dtype": "bfloat16",
            "conditioning_image_sha256": hashlib.sha256(
                args.image.read_bytes()
            ).hexdigest()
            if args.image
            else None,
            "mode": "video-prefix-continuation"
            if video is not None
            else "image-to-video"
            if args.image
            else "text-to-video",
            "conditioning_video_sha256": hashlib.sha256(
                args.conditioning_video.read_bytes()
            ).hexdigest()
            if args.conditioning_video
            else None,
            "conditioning_frames": len(video)
            if video is not None
            else (1 if args.image else 0),
            "conditioning_tail_sha256": hashlib.sha256(video.tobytes()).hexdigest()
            if video is not None
            else None,
            "conditioning_source_frames": video_source_frames,
            "prompt": args.prompt,
            "seed": args.seed,
            "steps": len(args.timesteps)
            if getattr(args, "timesteps", None)
            else args.steps,
            "saved_normalized_latents": getattr(args, "save_latents", False),
            "normalized_latents_sha256": hashlib.sha256(
                (args.output / "latents.safetensors").read_bytes()
            ).hexdigest()
            if getattr(args, "save_latents", False)
            else None,
            "width": args.width,
            "height": args.height,
            "frames": args.frames,
            "fps": 24,
            **getattr(pipe, "diagnostic_metadata", {}),
            "load_seconds": loaded - started,
            "generation_seconds": generated - loaded,
            "total_seconds": time.monotonic() - started,
            "mlx_peak_bytes": mx.get_peak_memory(),
            "process_peak_rss_bytes": resource.getrusage(
                resource.RUSAGE_SELF
            ).ru_maxrss,
        },
    )


def failure_message(output, exit_code):
    reason = None
    try:
        report = json.loads((output / "monitor.json").read_text())
        if isinstance(report, dict):
            reason = report.get("stop_reason")
    except (OSError, ValueError):
        pass
    message = (
        f"Benchmark stopped: {reason}."
        if reason
        else f"Benchmark worker failed (exit code {exit_code})."
    )
    if reason and ("memory" in reason or "RSS" in reason or "swap" in reason):
        message += " Close memory-heavy applications and unload other AI models before retrying."
        message += " If it stops again, the streamed runtime needs further investigation; reducing output size may not fix loading pressure."
    message += f"\nWorker log: {output / 'run.log'}"
    try:
        tail = "\n".join(
            (output / "run.log").read_text(errors="replace").splitlines()[-20:]
        )
        if tail:
            message += "\nLast worker output:\n" + tail
    except OSError:
        pass
    return message


def run(args):
    python = args.root / "runtime/bin/python"
    if not python.exists():
        raise RuntimeError("Run --prepare before --run.")
    args.output.mkdir(parents=True, exist_ok=False)
    command = [
        str(python),
        "-u",
        str(Path(__file__).resolve()),
        "--worker",
        "--root",
        str(args.root),
        "--output",
        str(args.output),
        "--width",
        str(args.width),
        "--height",
        str(args.height),
        "--frames",
        str(args.frames),
        "--steps",
        str(args.steps),
        "--bits",
        str(args.bits),
        "--seed",
        str(args.seed),
        "--prompt",
        args.prompt,
    ]
    if getattr(args, "save_latents", False):
        command += ["--save-latents"]
    if getattr(args, "save_frames", False):
        command += ["--save-frames"]
    if getattr(args, "timesteps", None):
        command += ["--timesteps", *map(str, args.timesteps)]
    if getattr(args, "diagnostic_arm", None):
        command += ["--diagnostic-arm", args.diagnostic_arm]
    if args.image:
        command += ["--image", str(args.image.resolve())]
    if getattr(args, "conditioning_video", None):
        command += [
            "--conditioning-video",
            str(args.conditioning_video.resolve()),
            "--conditioning-frames",
            str(args.conditioning_frames),
        ]
    run_guarded(args.root, args.output, command)


def run_guarded(root, output, command):
    python = root / "runtime/bin/python"
    # Monitor from the isolated interpreter so the host needs only the stdlib.
    monitor = """import json, psutil, subprocess, sys, time
from pathlib import Path
out=Path(sys.argv[1]); started=time.monotonic(); swap=psutil.swap_memory().sout
reason=None; peak=0
with (out/'run.log').open('w') as log:
 p=subprocess.Popen(sys.argv[2:],stdout=log,stderr=subprocess.STDOUT)
 try:
  while p.poll() is None:
   try: rss=psutil.Process(p.pid).memory_info().rss
   except psutil.NoSuchProcess: break
   peak=max(peak,rss)
   if rss>11*1024**3: reason='process RSS exceeded 11 GiB'
   elif psutil.virtual_memory().available<2*1024**3: reason='system available memory below 2 GiB'
   elif psutil.swap_memory().sout-swap>1024**3: reason='system swap-out grew by more than 1 GiB'
   elif time.monotonic()-started>900: reason='15-minute timeout'
   if reason: break
   time.sleep(.25)
 finally:
  if p.poll() is None:
   p.terminate()
   try: p.wait(timeout=10)
   except subprocess.TimeoutExpired: p.kill(); p.wait()
 code=p.wait()
(out/'monitor.json').write_text(json.dumps(dict(exit_code=code,stop_reason=reason,peak_sampled_rss_bytes=peak,wall_seconds=time.monotonic()-started),indent=2)+'\\n')
sys.exit(1 if reason or code else 0)
"""
    result = subprocess.run(
        [str(python), "-c", monitor, str(output), *command], check=False
    )
    if result.returncode:
        raise RuntimeError(failure_message(output, result.returncode))
    print(f"Benchmark complete. Results: {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", action="store_true")
    action.add_argument("--run", action="store_true")
    action.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    conditioning = parser.add_mutually_exclusive_group()
    conditioning.add_argument("--image", type=Path)
    conditioning.add_argument("--conditioning-video", type=Path)
    parser.add_argument("--conditioning-frames", type=int, default=17)
    parser.add_argument(
        "--prompt",
        default="A red toy car rolls slowly across a wooden table, steady camera, soft daylight.",
    )
    parser.add_argument("--width", type=int, default=384)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--frames", type=int, default=25)
    parser.add_argument("--steps", type=int, choices=(4, 8), default=8)
    parser.add_argument("--timesteps", type=float, nargs="+", help=argparse.SUPPRESS)
    parser.add_argument("--save-latents", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--save-frames", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--bits",
        type=int,
        choices=(4, 8),
        default=4,
        help="Text encoder and DiT weight bits; VAE precision stays fixed.",
    )
    from regression_config import ARMS

    parser.add_argument("--diagnostic-arm", choices=tuple(ARMS), help=argparse.SUPPRESS)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    args.root = args.root.resolve()
    if args.diagnostic_arm and (args.timesteps or args.save_latents):
        parser.error("Diagnostic arms cannot override timesteps or save latents")
    if args.diagnostic_arm and (not args.image or args.conditioning_video):
        parser.error("Diagnostic arms require image conditioning")
    if args.diagnostic_arm and args.steps != ARMS[args.diagnostic_arm]["steps"]:
        parser.error("Step count must match the diagnostic arm")
    if args.width <= 0 or args.height <= 0 or args.width % 32 or args.height % 32:
        parser.error("Width and height must be positive multiples of 32.")
    if args.frames < 9 or (args.frames - 1) % 8 or args.steps < 1:
        parser.error("Frames must be 8k+1 (at least 9); steps must be positive.")
    if args.conditioning_video:
        from video_conditioning import validate_overlap

        try:
            validate_overlap(args.conditioning_frames)
        except ValueError as error:
            parser.error(str(error))
        if args.conditioning_frames >= args.frames:
            parser.error("Conditioning frames must be fewer than output frames.")
    if args.worker:
        worker(args)
        return
    if args.run:
        args.output = (
            args.output or args.root / "runs" / time.strftime("%Y%m%d-%H%M%S")
        ).resolve()
        run(args)
        return
    files = manifest()
    report = {
        "source_revision": SOURCE_REV,
        "model_revision": MODEL_REV,
        "files": files,
        **storage(args.root, files),
    }
    print(json.dumps(report, indent=2))
    if args.prepare:
        args.root.mkdir(parents=True, exist_ok=True)
        write(args.root / "preflight.json", report)
        prepare(args.root, files)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)

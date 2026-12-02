#!/usr/bin/env python3
"""Compare corrected single-frame and 17-frame continuation from one shared clip."""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from benchmark_ltx import PROJECT, run, write
from chain_ltx import digest, ffmpeg_path, join_command
from experiment_config import COMPATIBILITY_PROFILE, checkpoint_timesteps

PROMPT = (
    "The red toy car rolls slowly forward to the right across the wooden table. "
    "Its wheels rotate naturally. Fixed camera, consistent daylight, unchanged car design."
)


def compare(args):
    if not args.image.is_file():
        raise RuntimeError("Starting image does not exist")
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError("Prepare the benchmark runtime first")
    if args.output.exists():
        raise FileExistsError(f"Output already exists: {args.output}")
    ffmpeg = ffmpeg_path(args.root)
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "status": "running",
        "compatibility_profile": COMPATIBILITY_PROFILE,
        "image_sha256": digest(args.image),
        "prompt": args.prompt,
        "timesteps": checkpoint_timesteps(8),
        "bits": 8,
        "width": 768,
        "height": 480,
        "fps": 24,
        "sampling_mode": "single-stage; no spatial upscaler",
        "rope_mode": "upstream-fp32-prefix",
        "jobs": {},
    }
    manifest = args.output / "comparison.json"
    write(manifest, report)
    start = args.output / "shared-start"
    jobs = [
        ("shared-start", 49, 42, args.image, None, 1),
        ("single-frame", 49, 43, start / "last.png", None, 1),
        ("trailing-17", 65, 43, None, start / "clip.mp4", 17),
    ]
    try:
        for name, frames, seed, image, video, overlap in jobs:
            print(
                f"Running {name}: {frames} frames, seed {seed}, 8 checkpoint steps",
                flush=True,
            )
            folder = args.output / name
            run(
                SimpleNamespace(
                    root=args.root,
                    output=folder,
                    width=768,
                    height=480,
                    frames=frames,
                    steps=8,
                    bits=8,
                    seed=seed,
                    prompt=args.prompt,
                    image=image,
                    conditioning_video=video,
                    conditioning_frames=overlap,
                )
            )
            report["jobs"][name] = json.loads((folder / "result.json").read_text())
            write(manifest, report)
            if video is not None or name == "single-frame":
                subprocess.run(
                    join_command(
                        ffmpeg,
                        [start / "clip.mp4", folder / "clip.mp4"],
                        args.output / f"{name}.mp4",
                        overlap_frames=overlap,
                    ),
                    check=True,
                )
        report.update(status="complete", joined_frames=97, joined_seconds=97 / 24)
        write(manifest, report)
    except Exception:
        report["status"] = "failed"
        write(manifest, report)
        raise
    print(f"Compare single-frame.mp4 and trailing-17.mp4 in {args.output}", flush=True)
    print(
        "Inspect car identity, continuing motion, background stability, and the seam at 2.04 seconds."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output is None:
        args.output = (
            args.root
            / "comparisons"
            / ("corrected-v4-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        )
    try:
        compare(args)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

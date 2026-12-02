#!/usr/bin/env python3
"""Run a 2x2 RoPE/schedule ablation against the earlier image-to-video baseline."""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from benchmark_ltx import MODEL_REV, PROJECT, SOURCE_REV, run, write
from compare_continuation import PROMPT
from regression_config import ARMS, REGRESSION_PROFILE


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def experiment(args):
    if not args.image.is_file():
        raise RuntimeError("Starting image does not exist")
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError("Prepare the benchmark runtime first")
    code = Path(__file__).resolve().parent
    identity = {
        "profile": REGRESSION_PROFILE,
        "source_revision": SOURCE_REV,
        "model_revision": MODEL_REV,
        "image_sha256": file_hash(args.image),
        "prompt": args.prompt,
        "seed": 42,
        "bits": 8,
        "width": 768,
        "height": 480,
        "frames": 49,
        "arms": ARMS,
        "code_sha256": {
            name: file_hash(code / name)
            for name in (
                "benchmark_ltx.py",
                "low_memory.py",
                "compatibility.py",
                "experiment_config.py",
                "regression_pipeline.py",
                "regression_config.py",
            )
        },
    }
    manifest = args.output / "experiment.json"
    if args.resume:
        saved = json.loads(manifest.read_text())
        if saved.get("identity") != identity:
            raise RuntimeError(
                "Resume inputs or implementation changed; use a fresh output folder"
            )
        report = saved
    else:
        args.output.mkdir(parents=True, exist_ok=False)
        report = {"status": "running", "identity": identity, "results": {}}
    write(manifest, report)
    try:
        for arm, settings in ARMS.items():
            folder = args.output / arm
            result = folder / "result.json"
            if args.resume and arm in report["results"]:
                if not all(
                    (folder / name).is_file()
                    for name in ("result.json", "clip.mp4", "preview.jpg")
                ):
                    raise RuntimeError(f"Completed arm {arm} is missing output files")
                saved_result = json.loads(result.read_text())
                if (
                    saved_result != report["results"][arm]
                    or saved_result.get("diagnostic_arm") != arm
                ):
                    raise RuntimeError(
                        f"Completed arm {arm} has inconsistent provenance"
                    )
                print(f"Reusing completed arm: {arm}", flush=True)
                continue
            if folder.exists():
                attempt = 1
                while folder.with_name(f"{arm}-attempt-{attempt}").exists():
                    attempt += 1
                folder.rename(folder.with_name(f"{arm}-attempt-{attempt}"))
            print(f"Running {arm} ({settings['steps']} steps)", flush=True)
            run(
                SimpleNamespace(
                    root=args.root,
                    output=folder,
                    image=args.image,
                    prompt=args.prompt,
                    conditioning_video=None,
                    conditioning_frames=17,
                    diagnostic_arm=arm,
                    width=768,
                    height=480,
                    frames=49,
                    bits=8,
                    seed=42,
                    steps=settings["steps"],
                )
            )
            report["results"][arm] = json.loads(result.read_text())
            write(manifest, report)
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
        "Review comparison.jpg first, then compare the five clip.mp4 files. Completion does not imply valid visual quality."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument("--image", type=Path)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--render", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.render:
        from regression_preview import combine_previews

        combine_previews(args.render, ARMS)
        return 0
    if not args.image:
        parser.error("--image is required")
    if args.resume and args.output is None:
        parser.error("--resume requires --output")
    if args.output is None:
        args.output = (
            args.root / "regressions" / datetime.now().strftime("%Y%m%d-%H%M%S")
        )
    try:
        experiment(args)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

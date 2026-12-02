#!/usr/bin/env python3
"""Generate three independent base clips to assess subject and camera stability."""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from benchmark_ltx import MODEL_REV, PROJECT, SOURCE_REV, run, write
from experiment_config import COMPATIBILITY_PROFILE, checkpoint_timesteps
from quality_cases import CASES, QUALITY_SUITE


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(args):
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError("Prepare the benchmark runtime first")
    for case in CASES.values():
        if not (args.inputs / case["image"]).is_file():
            raise RuntimeError(
                f"Missing starting image: {args.inputs / case['image']}. Supply --inputs with toy-car.png, cat.png and pendulum.png."
            )
    code = Path(__file__).resolve().parent
    identity = {
        "suite": QUALITY_SUITE,
        "compatibility_profile": COMPATIBILITY_PROFILE,
        "source_revision": SOURCE_REV,
        "model_revision": MODEL_REV,
        "width": 768,
        "height": 480,
        "frames": 49,
        "fps": 24,
        "bits": 8,
        "steps": 8,
        "seed": 42,
        "timesteps": checkpoint_timesteps(8),
        "cases": {
            name: {**case, "image_sha256": digest(args.inputs / case["image"])}
            for name, case in CASES.items()
        },
        "code_sha256": {
            name: digest(code / name)
            for name in (
                "validate_quality.py",
                "quality_cases.py",
                "benchmark_ltx.py",
                "low_memory.py",
                "compatibility.py",
                "experiment_config.py",
            )
        },
    }
    manifest = args.output / "quality.json"
    if args.resume:
        report = json.loads(manifest.read_text())
        if report.get("identity") != identity:
            raise RuntimeError(
                "Resume images, settings or implementation changed; use a fresh output folder"
            )
    else:
        args.output.mkdir(parents=True, exist_ok=False)
        report = {
            "status": "running",
            "visual_review": "pending",
            "identity": identity,
            "results": {},
        }
    report["status"] = "running"
    write(manifest, report)
    try:
        for name, case in CASES.items():
            folder = args.output / name
            if args.resume and name in report["results"]:
                if not all(
                    (folder / filename).is_file()
                    for filename in ("clip.mp4", "preview.jpg", "result.json")
                ):
                    raise RuntimeError(f"Completed case {name} is missing outputs")
                if (
                    json.loads((folder / "result.json").read_text())
                    != report["results"][name]
                ):
                    raise RuntimeError(
                        f"Completed case {name} has inconsistent provenance"
                    )
                print(f"Reusing completed case: {name}", flush=True)
                continue
            if folder.exists():
                attempt = 1
                while folder.with_name(f"{name}-attempt-{attempt}").exists():
                    attempt += 1
                folder.rename(folder.with_name(f"{name}-attempt-{attempt}"))
            print(f"Generating {name}: 768x480, 49 frames, 8-bit, 8 steps", flush=True)
            run(
                SimpleNamespace(
                    root=args.root,
                    output=folder,
                    image=args.inputs / case["image"],
                    prompt=case["prompt"],
                    width=768,
                    height=480,
                    frames=49,
                    bits=8,
                    steps=8,
                    seed=42,
                    conditioning_video=None,
                    conditioning_frames=1,
                )
            )
            result = json.loads((folder / "result.json").read_text())
            if (
                result.get("compatibility_profile") != COMPATIBILITY_PROFILE
                or result.get("conditioning_image_sha256")
                != identity["cases"][name]["image_sha256"]
            ):
                raise RuntimeError(f"Unexpected output provenance for {name}")
            report["results"][name] = result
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
        "Open comparison.jpg, then watch each case's clip.mp4. Visual review remains pending; completion is not a quality score."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--render", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.render:
        from regression_preview import combine_previews

        combine_previews(args.render, CASES)
        return 0
    if args.resume and args.output is None:
        parser.error("--resume requires --output")
    if args.inputs is None:
        args.inputs = args.root / "inputs/quality-validation-v1"
    if args.output is None:
        args.output = args.root / "quality" / datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        validate(args)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

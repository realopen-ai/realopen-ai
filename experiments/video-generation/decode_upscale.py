#!/usr/bin/env python3
"""Recover a completed refinement checkpoint using the bounded decoder only."""

import argparse
import json
import shutil
import struct
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from benchmark_ltx import MODEL_REV, PROJECT, SOURCE_REV, run_guarded, write
from experiment_config import COMPATIBILITY_PROFILE
from quality_cases import CASES
from upscale_ltx import FIRST_PASS, PROFILE, UPSCALER, digest


def validate_source(root, source):
    report = json.loads((source / "experiment.json").read_text())
    identity = report["identity"]
    if (
        identity.get("profile") != PROFILE
        or identity.get("compatibility_profile") != COMPATIBILITY_PROFILE
        or identity.get("model_revision") != MODEL_REV
        or identity.get("source_revision") != SOURCE_REV
    ):
        raise RuntimeError("Source refinement uses an unsupported generation profile")
    case, frames = identity["case"], identity["frames"]
    if case not in CASES or frames < 9 or (frames - 1) % 8:
        raise RuntimeError("Unsupported source case or frame count")
    image = root / "inputs/quality-validation-v1" / CASES[case]["image"]
    base = source / "base"
    base_result = json.loads((base / "result.json").read_text())
    if (
        identity.get("image_sha256") != digest(image)
        or identity.get("prompt") != CASES[case]["prompt"]
        or identity.get("upscaler_sha256") != digest(root / "models" / UPSCALER)
        or base_result != report.get("base_result")
        or base_result.get("timesteps") != FIRST_PASS
        or base_result.get("normalized_latents_sha256")
        != digest(base / "latents.safetensors")
    ):
        raise RuntimeError("Source generation provenance has changed")
    phases = json.loads((source / "refined/phases.json").read_text())
    if "refinement" not in phases:
        raise RuntimeError("Source does not record a completed refinement phase")
    latents = source / "refined/latents.safetensors"
    with latents.open("rb") as handle:
        length = struct.unpack("<Q", handle.read(8))[0]
        if length > 1024 * 1024:
            raise RuntimeError("Invalid refined latent header")
        header = json.loads(handle.read(length))
    tensors = {key: value for key, value in header.items() if key != "__metadata__"}
    expected = [1, (frames - 1) // 8 + 1, 30, 48, 128]
    if set(tensors) != {"latents"} or tensors["latents"]["shape"] != expected:
        raise RuntimeError("Saved refinement has unexpected dimensions")
    return report, image, latents, phases


def recover(args):
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError("Prepared experiment runtime is missing")
    report, image, latents, phases = validate_source(args.root, args.source)
    args.output.mkdir(parents=True, exist_ok=False)
    refined = args.output / "refined"
    refined.mkdir()
    base = args.output / "base"
    base.mkdir()
    shutil.copyfile(args.source / "base/clip.mp4", base / "clip.mp4")
    shutil.copyfile(args.source / "lanczos-720p.mp4", args.output / "lanczos-720p.mp4")
    code = Path(__file__).resolve().parent
    recovered = {
        "status": "running",
        "mode": "decode-only-recovery",
        "identity": report["identity"],
        "source_experiment": str(args.source.resolve()),
        "source_refined_latents_sha256": digest(latents),
        "source_generation_phases": phases,
        "base_result": report["base_result"],
        "decoder_code_sha256": {
            name: digest(code / name)
            for name in (
                "low_memory.py",
                "upscale_pipeline.py",
                "upscale_ltx.py",
                "decode_upscale.py",
            )
        },
        "visual_review": "pending",
    }
    manifest = args.output / "experiment.json"
    write(manifest, recovered)
    command = [
        str(args.root / "runtime/bin/python"),
        "-u",
        str(code / "upscale_ltx.py"),
        "--worker",
        "--root",
        str(args.root),
        "--output",
        str(refined),
        "--base",
        str(args.source / "base"),
        "--decode-latents",
        str(latents),
        "--image",
        str(image),
        "--prompt",
        report["identity"]["prompt"],
        "--frames",
        str(report["identity"]["frames"]),
    ]
    try:
        run_guarded(args.root, refined, command)
        recovered["refined_result"] = json.loads((refined / "result.json").read_text())
        subprocess.run(
            [
                str(args.root / "runtime/bin/python"),
                str(code / "upscale_ltx.py"),
                "--render",
                str(args.output),
            ],
            check=True,
        )
        recovered["status"] = "complete"
        write(manifest, recovered)
    except Exception:
        recovered["status"] = "failed"
        write(manifest, recovered)
        raise
    print(f"Recovered comparison: {args.output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output is None:
        args.output = (
            args.root
            / "upscaling"
            / ("decoded-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        )
    try:
        recover(args)
    except (
        RuntimeError,
        OSError,
        ValueError,
        KeyError,
        subprocess.CalledProcessError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

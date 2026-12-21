#!/usr/bin/env python3
"""Generate sequential image-conditioned LTX clips, then join their frames."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from benchmark_ltx import MODEL_REV, PROJECT, SOURCE_REV, run, write
from experiment_config import COMPATIBILITY_PROFILE, checkpoint_timesteps
from video_conditioning import validate_overlap


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def join_command(ffmpeg, clips, output, overlap_frames=1):
    validate_overlap(overlap_frames)
    command = [
        str(ffmpeg),
        "-nostdin",
        "-n",
        "-loglevel",
        "error",
        "-filter_complex_threads",
        "1",
    ]
    for clip in clips:
        command += ["-i", str(clip)]
    filters = []
    for index in range(len(clips)):
        # Later clips include an overlapping prefix already shown at the seam.
        start = 0 if index == 0 else overlap_frames
        filters.append(
            f"[{index}:v]trim=start_frame={start},setpts=PTS-STARTPTS[v{index}]"
        )
    labels = "".join(f"[v{i}]" for i in range(len(clips)))
    filters.append(f"{labels}concat=n={len(clips)}:v=1:a=0,settb=1/24,setpts=N[joined]")
    command += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[joined]",
        "-an",
        "-r",
        "24",
        "-fps_mode",
        "cfr",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    return command


def ffmpeg_path(root):
    python = root / "runtime/bin/python"
    return subprocess.check_output(
        [
            str(python),
            "-c",
            "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())",
        ],
        text=True,
    ).strip()


def chain(args):
    overlap = getattr(args, "overlap_frames", 1)
    validate_overlap(overlap)
    if overlap > args.frames:
        raise RuntimeError("Overlap cannot exceed the initial segment frame count.")
    if not args.image.is_file():
        raise RuntimeError("Starting image does not exist.")
    if not (args.root / "runtime/bin/python").is_file():
        raise RuntimeError(
            "Prepare the benchmark runtime first with benchmark_ltx.py --prepare."
        )
    prompts = args.prompt * args.segments if len(args.prompt) == 1 else args.prompt
    if len(prompts) != args.segments:
        raise RuntimeError(
            "Supply one shared --prompt, or one --prompt for each segment."
        )
    ffmpeg = ffmpeg_path(args.root)
    previous = None
    if getattr(args, "resume", False):
        if not (args.output / "chain.json").is_file():
            raise RuntimeError(
                "Resume requires an existing output directory with chain.json."
            )
        previous = json.loads((args.output / "chain.json").read_text())
        if previous.get("status") == "complete":
            raise RuntimeError(
                "This chain is already complete; its results were left unchanged."
            )
    else:
        args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = {
        "status": "running",
        "source_revision": SOURCE_REV,
        "compatibility_profile": COMPATIBILITY_PROFILE,
        "timesteps": checkpoint_timesteps(args.steps),
        "model_revision": MODEL_REV,
        "width": args.width,
        "height": args.height,
        "fps": 24,
        "frames_per_segment": args.frames,
        "overlap_frames": overlap,
        "continuation_window_frames": args.frames + overlap - 1,
        "new_frames_per_continuation": args.frames - 1,
        "requested_segments": args.segments,
        "bits": args.bits,
        "steps": args.steps,
        "base_seed": args.seed,
        "starting_image_sha256": digest(args.image),
        "segments": [],
        "seam_policy": f"drop {overlap} overlapping frames from each continuation; no blending",
    }
    if previous is not None:
        keys = [
            "source_revision",
            "compatibility_profile",
            "timesteps",
            "model_revision",
            "width",
            "height",
            "fps",
            "frames_per_segment",
            "overlap_frames",
            "requested_segments",
            "bits",
            "steps",
            "base_seed",
            "starting_image_sha256",
        ]
        for key in keys:
            if previous.get(key) != report[key]:
                raise RuntimeError(f"Resume configuration mismatch: {key}")
        report["previous_attempt_seconds"] = previous.get("total_seconds", 0)
    manifest = args.output / "chain.json"
    write(manifest, report)
    conditioning = args.image
    clips = []
    try:
        for index, prompt in enumerate(prompts):
            folder = args.output / f"segment-{index + 1:02d}"
            print(
                f"Segment {index + 1}/{args.segments}: seed {args.seed + index}",
                flush=True,
            )
            result_path = folder / "result.json"
            if previous is not None and result_path.is_file():
                saved = json.loads(result_path.read_text())
                expected = {
                    "compatibility_profile": COMPATIBILITY_PROFILE,
                    "seed": args.seed + index,
                    "prompt": prompt,
                    "frames": args.frames + (overlap - 1 if index > 0 else 0),
                    "width": args.width,
                    "height": args.height,
                    "steps": args.steps,
                    "text_encoder_bits": args.bits,
                    "transformer_bits": args.bits,
                }
                if any(saved.get(key) != value for key, value in expected.items()):
                    raise RuntimeError(
                        f"Completed segment {index + 1} settings do not match resume request."
                    )
                if not (folder / "clip.mp4").is_file():
                    raise RuntimeError(
                        f"Completed segment {index + 1} video is missing."
                    )
                print(f"Reusing completed segment {index + 1}", flush=True)
            else:
                if folder.exists():
                    attempt = 1
                    archived = folder.with_name(folder.name + f"-attempt-{attempt}")
                    while archived.exists():
                        attempt += 1
                        archived = folder.with_name(folder.name + f"-attempt-{attempt}")
                    folder.rename(archived)
                run(
                    SimpleNamespace(
                        root=args.root,
                        output=folder,
                        image=conditioning if index == 0 or overlap == 1 else None,
                        conditioning_video=clips[-1]
                        if index > 0 and overlap > 1
                        else None,
                        conditioning_frames=overlap,
                        width=args.width,
                        height=args.height,
                        frames=args.frames + (overlap - 1 if index > 0 else 0),
                        steps=args.steps,
                        bits=args.bits,
                        seed=args.seed + index,
                        prompt=prompt,
                    )
                )
            result = json.loads((folder / "result.json").read_text())
            if (
                result.get("status") != "complete"
                or not (folder / "last.png").is_file()
            ):
                raise RuntimeError(
                    f"Segment {index + 1} did not produce a complete result."
                )
            if index > 0 and overlap > 1:
                if (
                    result.get("conditioning_video_sha256") != digest(clips[-1])
                    or result.get("conditioning_frames") != overlap
                ):
                    raise RuntimeError(
                        f"Segment {index + 1} video prefix does not match."
                    )
            elif result.get("conditioning_image_sha256") != digest(conditioning):
                raise RuntimeError(
                    f"Segment {index + 1} conditioning image does not match."
                )
            clips.append(folder / "clip.mp4")
            report["segments"].append(
                {
                    "directory": folder.name,
                    "result": result,
                    "last_frame_sha256": digest(folder / "last.png"),
                }
            )
            write(manifest, report)
            conditioning = folder / "last.png"
        if (args.output / "joined.mp4").exists():
            raise RuntimeError(
                "Joined output already exists; completed segments were preserved."
            )
        print("Joining clips without transition blending...", flush=True)
        subprocess.run(
            join_command(
                ffmpeg, clips, args.output / "joined.mp4", overlap_frames=overlap
            ),
            check=True,
        )
        report.update(
            status="complete",
            total_seconds=time.monotonic() - started,
            joined_frames=args.segments * args.frames - (args.segments - 1),
            joined_duration_seconds=(args.segments * args.frames - (args.segments - 1))
            / 24,
            max_segment_mlx_peak_bytes=max(
                s["result"]["mlx_peak_bytes"] for s in report["segments"]
            ),
        )
    except BaseException as error:
        report.update(
            status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
            error=str(error),
            total_seconds=time.monotonic() - started,
        )
        write(manifest, report)
        raise
    write(manifest, report)
    print(f"Complete: {args.output / 'joined.mp4'}", flush=True)
    print(f"Segment measurements and chain provenance: {manifest}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=PROJECT / "data/experiments/ltx-video-2b"
    )
    parser.add_argument(
        "--image",
        type=Path,
        required=True,
        help="Starting image; supplied locally, not generated by this script.",
    )
    parser.add_argument(
        "--prompt",
        action="append",
        required=True,
        help="Motion prompt. Repeat once per segment, or supply one prompt for all segments.",
    )
    parser.add_argument("--segments", type=int, default=3)
    parser.add_argument(
        "--overlap-frames",
        type=int,
        default=1,
        help="1 uses the previous final image; 9/17/25... jointly condition on that many trailing video frames.",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=73,
        help="8k+1 frames; default 73 is about 3 seconds at 24 fps.",
    )
    parser.add_argument("--width", type=int, default=768)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--bits", type=int, choices=(4, 8), default=8)
    parser.add_argument("--steps", type=int, choices=(4, 8), default=8)
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="First seed; incremented by one for each subsequent segment.",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse completed segments from an existing --output directory with matching settings.",
    )
    args = parser.parse_args()
    if args.resume and args.output is None:
        parser.error("--resume requires --output pointing to the failed chain.")
    if args.segments < 1 or args.steps < 1:
        parser.error("Segments and steps must be positive.")
    if args.frames < 9 or (args.frames - 1) % 8:
        parser.error("Frames must be 8k+1 and at least 9.")
    if min(args.width, args.height) <= 0 or args.width % 32 or args.height % 32:
        parser.error("Dimensions must be positive multiples of 32.")
    try:
        validate_overlap(args.overlap_frames)
    except ValueError as error:
        parser.error(str(error))
    if args.overlap_frames > args.frames:
        parser.error("Overlap cannot exceed the initial segment frame count.")
    args.root, args.image = args.root.resolve(), args.image.resolve()
    args.output = (
        args.output or args.root / "chains" / time.strftime("%Y%m%d-%H%M%S")
    ).resolve()
    chain(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(
            "Interrupted; completed segments remain in the output directory.",
            file=sys.stderr,
        )
        sys.exit(130)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)

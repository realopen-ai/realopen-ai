"""One resumable parent job, bounded inference calls, and one published video."""

import asyncio
import base64
from contextlib import aclosing
import hashlib
import json
import secrets
import shutil

from app.services.video import studio as studio_video, continuation, runtime as video_runtime
from app.services.video.inference.catalog import REVISION

TRANSIENT = (
    "result.mp4",
    "with-audio.mp4",
    "prepared.mp4",
    "context.mp4",
    "joined.mp4",
    "concat-source.mp4",
    "concat.txt",
    "source-input.part.mp4",
    "sequence.json.part",
)


async def io(function, *args):
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


def digest(path):
    if path.is_symlink():
        raise ValueError("Invalid saved video input.")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cleanup(directory, completed=False):
    for name in TRANSIENT:
        (directory / name).unlink(missing_ok=True)
    if completed:
        for name in ("source.png", "source-input.mp4", "sequence.json"):
            (directory / name).unlink(missing_ok=True)
        segments = directory / "segments"
        if segments.is_symlink():
            segments.unlink()
        elif segments.exists():
            shutil.rmtree(segments)


def resumable(record, directory):
    if record["operation"] == "edit":
        return False
    if record["operation"] == "generate":
        return (directory / "source.png").is_file() and not (directory / "source.png").is_symlink()
    if (directory / "source-input.mp4").is_file() and not (
        directory / "source-input.mp4"
    ).is_symlink():
        return True
    try:
        studio_video.file(record["parameters"]["source_id"])
        return True
    except (OSError, ValueError, KeyError):
        return False


def save(directory, checkpoint):
    part = directory / "sequence.json.part"
    part.write_text(json.dumps(checkpoint))
    part.replace(directory / "sequence.json")


async def render(record, directory, progress):
    parameters = record["parameters"]
    seconds = parameters["seconds"]
    if type(seconds) is not int or not 1 <= seconds <= 30:
        raise ValueError("Choose a whole-number duration between 1 and 30 seconds.")
    model = parameters.get("model") or video_runtime.MODEL
    parameters["model"] = model
    if parameters.get("seed") is None:
        parameters["seed"] = secrets.randbelow(2**32)
    base_seed = parameters["seed"]
    extending = record["operation"] == "continue"
    sizes = [min(2, seconds - start) for start in range(0, seconds, 2)]
    total = len(sizes)
    progress({"message": "Preparing video", "segment": 1, "segments": total, "percent": 0})
    fingerprint = hashlib.sha256(
        json.dumps(
            {"operation": record["operation"], "parameters": parameters, "revision": REVISION},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    manifest = directory / "sequence.json"
    segments = directory / "segments"
    if segments.is_symlink() or manifest.is_symlink():
        raise ValueError("Invalid saved video checkpoint.")
    segments.mkdir(exist_ok=True)
    source = directory / ("source-input.mp4" if extending else "source.png")
    if not manifest.exists():
        source_frames = 0
        if extending:
            if source.is_file() and not source.is_symlink():
                source_frames = await continuation.frame_count(source)
                if source_frames + seconds * 24 > 720:
                    raise ValueError("The extended video must fit within 30 seconds.")
            else:
                info = await continuation.inspect(parameters["source_id"], seconds)
                source_frames = info["frames"]
                part = directory / "source-input.part.mp4"
                await continuation.normalize_source(parameters["source_id"], info, part)
                part.replace(source)
        checkpoint = {
            "version": 1,
            "fingerprint": fingerprint,
            "input_sha256": await io(digest, source),
            "source_frames": source_frames,
            "completed": [],
        }
        save(directory, checkpoint)
    else:
        checkpoint = json.loads(manifest.read_text())
        if (
            checkpoint.get("version") != 1
            or checkpoint.get("fingerprint") != fingerprint
            or checkpoint.get("input_sha256") != await io(digest, source)
        ):
            raise ValueError("The saved video inputs changed. Start a new job.")
    entries = checkpoint.get("completed")
    source_frames = checkpoint.get("source_frames")
    if (
        not isinstance(entries, list)
        or len(entries) > total
        or type(source_frames) is not int
        or not 0 <= source_frames <= 720
        or source_frames + seconds * 24 > 720
    ):
        raise ValueError("Invalid saved video checkpoint.")
    for index, entry in enumerate(entries):
        path = segments / f"{index:03}.mp4"
        if (
            entry.get("seed") != (base_seed + index) % 2**32
            or entry.get("frames") != sizes[index] * 24
            or entry.get("sha256") != await io(digest, path)
            or await continuation.frame_count(path) != sizes[index] * 24
        ):
            raise ValueError("A saved video segment changed. Start a new job.")
    for index in range(len(entries), total):
        chunk = sizes[index]
        segment_seed = (base_seed + index) % 2**32
        continuing = extending or index > 0
        label = f"Generating segment {index + 1} of {total}" if total > 1 else "Generating video"
        start_percent = int(sum(sizes[:index]) / seconds * 95)
        progress(
            {
                "message": label,
                "stage": "conditioning" if continuing else "waiting",
                "segment": index + 1,
                "segments": total,
                "step": 0,
                "steps": 0,
                "percent": start_percent,
            }
        )
        payload = {}
        if continuing:
            previous = source if index == 0 else segments / f"{index - 1:03}.mp4"
            count = source_frames if index == 0 else sizes[index - 1] * 24
            tail = await continuation.prepare_tail_file(previous, count, directory / "context.mp4")
            payload["video"] = base64.b64encode(tail).decode()
        else:
            payload["image"] = base64.b64encode(await io(source.read_bytes)).decode()
            payload["exact_frames"] = True
        result = None
        async with aclosing(
            video_runtime.events(
                "continue" if continuing else "generate",
                model=model,
                prompt=parameters["prompt"],
                seconds=chunk,
                seed=segment_seed,
                **payload,
            )
        ) as events:
            async for event in events:
                if event.get("event") == "error":
                    raise RuntimeError(event.get("message", "Video generation failed."))
                if event.get("event") == "done":
                    if result is not None:
                        raise ValueError("The worker returned multiple video segments.")
                    result = base64.b64decode(event["video"], validate=True)
                    if len(result) > 16 * 1024**2:
                        raise ValueError("Video segment exceeds its size limit.")
                else:
                    fraction = min(1, max(0, event.get("step", 0) / max(1, event.get("steps", 1))))
                    progress(
                        {
                            **event,
                            "message": f"{label} · {event.get('message') or event.get('stage') or 'Preparing'}",
                            "segment": index + 1,
                            "segments": total,
                            "percent": min(
                                95, int((sum(sizes[:index]) + chunk * fraction) / seconds * 95)
                            ),
                        }
                    )
        if not result:
            raise RuntimeError("The worker returned no video segment.")
        raw = directory / "result.mp4"
        await io(raw.write_bytes, result)
        expected = chunk * 24
        count = await continuation.frame_count(raw)
        # Older image-conditioned workers return their extra initial frame.
        if not continuing and count == expected + 1:
            prepared = directory / "prepared.mp4"
            await continuation.trim_segment(raw, prepared, expected)
            if await continuation.frame_count(prepared) != expected:
                raise ValueError("The video duration could not be normalized.")
            prepared.replace(raw)
        elif count != expected:
            raise ValueError("The extension returned an invalid frame count.")
        target = segments / f"{index:03}.mp4"
        raw.replace(target)
        entries.append(
            {
                "seed": segment_seed,
                "frames": expected,
                "conditioning_frames": 17 if continuing else 1,
                "sha256": await io(digest, target),
            }
        )
        save(directory, checkpoint)
        progress(
            {
                "message": f"Saved segment {index + 1} of {total}",
                "segment": index + 1,
                "segments": total,
                "percent": int(sum(sizes[: index + 1]) / seconds * 95),
            }
        )
    progress(
        {
            "message": "Saving video",
            "stage": "joining",
            "segment": total,
            "segments": total,
            "percent": 97,
        }
    )
    output = (
        await continuation.join_sequence(directory, total, extending)
        if extending or total > 1
        else segments / "000.mp4"
    )
    goal = source_frames + seconds * 24
    if extending:
        output = await continuation.restore_audio(directory, output, goal)
    if await continuation.frame_count(output) != goal:
        raise ValueError("The completed video has an invalid frame count.")
    info = await studio_video.media_converter.probe(output)
    if abs(info["duration"] - goal / 24) > 0.005:
        raise ValueError("The completed video has invalid timing.")
    return await studio_video.publish(
        output,
        name=parameters["prompt"],
        origin="generated",
        source_image=None if extending else await io(source.read_bytes),
        recipe={
            **parameters,
            "requested_seconds": seconds,
            "model": model,
            "steps": video_runtime.MODELS[model]["steps"],
            "bits": 8,
            "upscaler": "lanczos",
            "output": "720p",
            "segments": [
                {key: entry[key] for key in ("seed", "frames", "conditioning_frames")}
                for entry in entries
            ],
            **(
                {
                    "operation": "continue",
                    "source_frames": source_frames,
                    "new_frames": seconds * 24,
                    "conditioning_frames": 17,
                    "source_duration": source_frames / 24,
                }
                if extending
                else {}
            ),
        },
    )

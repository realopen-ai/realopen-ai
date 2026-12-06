"""Bounded tail preparation and lossless joining of Studio-generated clips."""

import asyncio
from contextlib import suppress
from fractions import Fraction
import json
import math
import shutil

from app.services.media import ffmpeg as media_ffmpeg
from app.services.video import studio as studio_video

OVERLAP = 17
MAX_SECONDS = 30
MAX_PREFIX_BYTES = 8 * 1024**2


def supported_asset(asset, seconds=1):
    duration = asset.get("duration", 0)
    return (
        type(duration) in (int, float)
        and math.isfinite(duration)
        and duration > 0
        and math.floor(duration * 24 + 0.5) >= OVERLAP
        and math.floor(duration * 24 + 0.5) + seconds * 24 <= MAX_SECONDS * 24
    )


async def inspect(ident, seconds):
    asset = await asyncio.to_thread(studio_video.detail, ident)
    if not supported_asset(asset, seconds):
        raise ValueError(
            "Choose a video with at least 17 frames; the extended video must fit within 30 seconds. Trim longer videos in Edit first."
        )
    return {"asset": asset, "frames": math.floor(asset["duration"] * 24 + 0.5)}


async def normalize_source(ident, info, target):
    source = studio_video.file(ident)
    # Canonical sources retain their encoded video frames; other uploads are fitted
    # inside the landscape canvas so portrait content is not cropped away.
    try:
        canonical = (
            info["asset"]["origin"] == "generated"
            and info["asset"]["width"] == 1152
            and info["asset"]["height"] == 720
            and await frame_count(source) == info["frames"]
        )
    except (ValueError, KeyError):
        canonical = False
    if canonical:
        copying = asyncio.create_task(asyncio.to_thread(shutil.copyfile, source, target))
        try:
            await asyncio.shield(copying)
        except asyncio.CancelledError:
            await copying
            raise
    else:
        filters = "fps=24,scale=1152:720:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,pad=1152:720:(ow-iw)/2:(oh-ih)/2,setsar=1,tpad=stop_mode=clone:stop_duration=30"
        async with media_ffmpeg.slots:
            await media_ffmpeg.run(
                [
                    "-protocol_whitelist",
                    "file,pipe",
                    "-format_whitelist",
                    studio_video.media_converter.DEMUXERS,
                    "-i",
                    str(source),
                    "-map",
                    "0:V:0",
                    "-map",
                    "0:a:0?",
                    "-vf",
                    filters,
                    "-frames:v",
                    str(info["frames"]),
                    "-t",
                    str(info["frames"] / 24),
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-threads",
                    "1",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-af",
                    "apad",
                    "-movflags",
                    "+faststart",
                    str(target),
                ],
                timeout=120,
            )
    if await frame_count(target) != info["frames"]:
        raise ValueError("The source video could not be normalized to its expected duration.")


async def restore_audio(directory, video, frames):
    source = directory / "source-input.mp4"
    info = await studio_video.media_converter.probe(source)
    if not info["audio"]:
        return video
    target = directory / "with-audio.mp4"
    async with media_ffmpeg.slots:
        await media_ffmpeg.run(
            [
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov",
                "-i",
                str(video),
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-af",
                "apad",
                "-t",
                str(frames / 24),
                "-movflags",
                "+faststart",
                str(target),
            ],
            timeout=120,
        )
    return target


async def frame_count(path):
    executable = shutil.which("ffprobe")
    if not executable:
        raise RuntimeError("FFmpeg is unavailable.")
    process = await asyncio.create_subprocess_exec(
        executable,
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        "mov",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate,nb_frames",
        "-of",
        "json",
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        data, _ = await asyncio.wait_for(process.communicate(), 20)
        if process.returncode or len(data) > 65536:
            raise ValueError("The source video is unavailable.")
        info = json.loads(data)["streams"][0]
        frames = int(info["nb_frames"])
        if (
            info["codec_name"],
            info["width"],
            info["height"],
            Fraction(info["avg_frame_rate"]),
        ) != ("h264", 1152, 720, 24) or not 0 < frames <= MAX_SECONDS * 24:
            raise ValueError("Continuation requires 24 fps H.264 video at 720p.")
    except (KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
        raise ValueError("The source video timing is unavailable.") from exc
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return frames


async def prepare_tail(ident, frames, target):
    return await prepare_tail_file(studio_video.file(ident), frames, target)


async def prepare_tail_file(source, frames, target):
    async with media_ffmpeg.slots:
        await media_ffmpeg.run(
            [
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov",
                "-i",
                str(source),
                "-map",
                "0:V:0",
                "-an",
                "-vf",
                f"trim=start_frame={frames - OVERLAP},setpts=PTS-STARTPTS,scale=768:480:flags=lanczos",
                "-frames:v",
                str(OVERLAP),
                "-r",
                "24",
                "-fps_mode",
                "cfr",
                "-c:v",
                "libx264",
                "-crf",
                "12",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(target),
            ],
            timeout=60,
        )
    if target.stat().st_size > MAX_PREFIX_BYTES:
        raise ValueError("The conditioning tail exceeds its size limit.")
    return await asyncio.to_thread(target.read_bytes)


async def append(ident, extension, directory):
    # Fixed manifest entries cannot introduce URLs or user-controlled concat syntax.
    if extension != directory / "result.mp4":
        raise ValueError("Invalid continuation output.")
    source_copy = directory / "concat-source.mp4"
    manifest = directory / "concat.txt"
    target = directory / "joined.mp4"
    try:
        copying = asyncio.create_task(
            asyncio.to_thread(shutil.copyfile, studio_video.file(ident), source_copy)
        )
        try:
            await asyncio.shield(copying)
        except asyncio.CancelledError:
            await copying
            raise
        manifest.write_text("file 'concat-source.mp4'\nfile 'result.mp4'\n")
        async with media_ffmpeg.slots:
            await media_ffmpeg.run(
                [
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    "concat",
                    "-safe",
                    "1",
                    "-i",
                    str(manifest),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-c:v",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(target),
                ],
                timeout=60,
            )
        return target
    finally:
        source_copy.unlink(missing_ok=True)
        manifest.unlink(missing_ok=True)


async def trim_segment(source, target, frames):
    async with media_ffmpeg.slots:
        await media_ffmpeg.run(
            [
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-an",
                "-vf",
                f"trim=end_frame={frames},setpts=PTS-STARTPTS",
                "-r",
                "24",
                "-fps_mode",
                "cfr",
                "-c:v",
                "libx264",
                "-crf",
                "18",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(target),
            ],
            timeout=60,
        )


async def join_sequence(directory, count, include_source):
    if type(count) is not int or not 1 <= count <= 15:
        raise ValueError("Invalid video segment count.")
    names = (["source-input.mp4"] if include_source else []) + [
        f"segments/{index:03}.mp4" for index in range(count)
    ]
    manifest = directory / "concat.txt"
    target = directory / "joined.mp4"
    try:
        manifest.write_text("".join(f"file '{name}'\n" for name in names))
        async with media_ffmpeg.slots:
            await media_ffmpeg.run(
                [
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    "concat",
                    "-safe",
                    "1",
                    "-i",
                    str(manifest),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-c:v",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(target),
                ],
                timeout=60,
            )
        return target
    finally:
        manifest.unlink(missing_ok=True)

"""Temporary local media conversions. Uploaded names never form filesystem paths."""

import asyncio
import json
import math
import re
import shutil
import time
import sys
from contextlib import suppress
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal
from app.config import settings
from app.services.media import ffmpeg as media_ffmpeg
from PIL import features

MAX_UPLOAD = 100 * 1024**2
MAX_OUTPUT = 200 * 1024**2
LIFETIME = 3600
MAX_SESSIONS = 20
DEMUXERS = "png_pipe,jpeg_pipe,webp_pipe,bmp_pipe,tiff_pipe,image2,image2pipe,gif,apng,wav,mp3,flac,ogg,aac,mov,matroska,webm,avi,mpeg,mpegts"
# extension, media type, encoder, muxer, category
FORMATS = {
    "png": ("png", "image/png", "png", "image2", "image"),
    "jpeg": ("jpg", "image/jpeg", "mjpeg", "image2", "image"),
    "webp": ("webp", "image/webp", "libwebp", "image2", "image"),
    "tiff": ("tiff", "image/tiff", "tiff", "image2", "image"),
    "wav": ("wav", "audio/wav", "pcm_s16le", "wav", "audio"),
    "mp3": ("mp3", "audio/mpeg", "libmp3lame", "mp3", "audio"),
    "flac": ("flac", "audio/flac", "flac", "flac", "audio"),
    "ogg": ("ogg", "audio/ogg", "libopus", "ogg", "audio"),
    "mp4": ("mp4", "video/mp4", "libx264", "mp4", "video"),
    "webm": ("webm", "video/webm", "libvpx-vp9", "webm", "video"),
    "gif": ("gif", "image/gif", "gif", "gif", "animation"),
}
_active = set()
_upload_lock = asyncio.Lock()


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[
        "png", "jpeg", "webp", "tiff", "wav", "mp3", "flac", "ogg", "mp4", "webm", "gif"
    ]
    quality: Literal["small", "balanced", "high"] = "balanced"
    max_edge: Literal[0, 640, 1280, 1920, 2560, 3840] = 0
    bitrate: Literal[128, 192, 320] = 192
    fps: Literal[8, 12, 24] = 12
    gif_seconds: int = Field(default=10, ge=1, le=30)
    trim_start: float = Field(default=0, ge=0, le=1800, allow_inf_nan=False)
    trim_end: float | None = Field(default=None, gt=0, le=1800, allow_inf_nan=False)

    @model_validator(mode="after")
    def valid_trim_order(self):
        if self.trim_end is not None and self.trim_end <= self.trim_start:
            raise ValueError("Trim end must be after trim start")
        return self


class TrimRangeError(ValueError):
    pass


def trim_range(info, options):
    if info["kind"] == "image":
        return 0, None
    start = options.trim_start
    duration = info["duration"]
    if duration > 0 and start >= duration:
        raise TrimRangeError("Trim start is outside this file")
    end = options.trim_end
    if duration > 0:
        end = min(end, duration) if end is not None else duration
    length = end - start if end is not None else None
    if length is not None and length <= 0:
        raise TrimRangeError("Empty trim range")
    if options.format == "gif":
        if options.trim_end is not None and length is not None and length > 30:
            raise TrimRangeError("GIF segment exceeds 30 seconds")
        if options.trim_end is None:
            length = min(length, options.gif_seconds) if length is not None else options.gif_seconds
    return start, length


def root():
    return settings.get_data_dir() / "studio-conversions"


def folder(ident):
    # UUID normalization prevents path components and returns a canonical identifier.
    ident = str(UUID(str(ident)))
    path = root() / ident
    if path.is_symlink() or not path.resolve().is_relative_to(root().resolve()):
        raise ValueError("Invalid conversion")
    return path


def cleanup():
    if not root().exists():
        return
    for path in root().iterdir():
        try:
            ident = str(UUID(path.name))
            if (
                ident not in _active
                and not path.is_symlink()
                and time.time() - path.stat().st_mtime > LIFETIME
            ):
                shutil.rmtree(folder(ident))
        except (OSError, ValueError):
            continue


def config():
    cleanup()
    encoders, muxers = media_ffmpeg.inventory()
    ready = bool(shutil.which("ffmpeg") and shutil.which("ffprobe") and encoders)
    return {
        "ready": ready,
        "max_upload_bytes": MAX_UPLOAD,
        "expires_seconds": LIFETIME,
        "formats": [
            {
                "id": key,
                "kind": value[4],
                "available": ready
                and (
                    (value[2] in encoders and value[3] in muxers)
                    or (
                        key == "webp"
                        and features.check("webp")
                        and "png" in encoders
                        and "image2" in muxers
                    )
                )
                and (
                    key not in ("mp4", "webm") or ("aac" if key == "mp4" else "libopus") in encoders
                ),
            }
            for key, value in FORMATS.items()
        ],
    }


def load(ident):
    target = folder(ident)
    if time.time() - target.stat().st_mtime > LIFETIME:
        raise FileNotFoundError("Conversion expired")
    for name in ("source", "metadata.json"):
        if (target / name).is_symlink():
            raise ValueError("Invalid conversion")
    return json.loads((target / "metadata.json").read_text())


def _write(target, info):
    staged = target / "metadata.tmp"
    staged.write_text(json.dumps(info))
    staged.replace(target / "metadata.json")
    target.touch()


async def probe(source, *, oriented=False):
    executable = shutil.which("ffprobe")
    if not executable:
        raise RuntimeError("FFmpeg is unavailable")
    process = await asyncio.create_subprocess_exec(
        executable,
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        DEMUXERS,
        "-show_entries",
        "format=duration,format_name:stream=codec_type,codec_name,width,height,duration:stream_disposition=attached_pic:stream_side_data=rotation",
        "-of",
        "json",
        str(source),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        data, _ = await asyncio.wait_for(process.communicate(), 20)
        if process.returncode or len(data) > 1024**2:
            raise ValueError("Choose a supported image, audio, video, or GIF file.")
        value = json.loads(data)
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    streams = value.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = any(s.get("codec_type") == "audio" for s in streams)
    if not video and not audio:
        raise ValueError("This file contains no supported media.")
    container = value.get("format", {}).get("format_name", "")
    duration = float(value.get("format", {}).get("duration") or (video or {}).get("duration") or 0)
    if not math.isfinite(duration) or duration < 0 or duration > 1800:
        raise ValueError("Use media up to 30 minutes long.")
    width, height = (int(video.get("width", 0)), int(video.get("height", 0))) if video else (0, 0)
    if video and (
        min(width, height) < 1 or max(width, height) > 8192 or width * height > 40_000_000
    ):
        raise ValueError("Use images or video up to 8192 pixels per side and 40 megapixels.")
    if oriented and video:
        rotation = next(
            (
                float(item["rotation"])
                for item in video.get("side_data_list", [])
                if "rotation" in item
            ),
            0,
        )
        if not math.isfinite(rotation) or rotation % 90:
            raise ValueError("Use videos with a standard 90-degree orientation.")
        if int(rotation) % 180:
            width, height = height, width
    kind = "audio"
    if video:
        kind = (
            "animation"
            if container in ("gif", "apng")
            else "image"
            if container.endswith("_pipe") or container in ("image2", "image2pipe")
            else "video"
        )
    result = {"kind": kind, "width": width, "height": height, "duration": duration, "audio": audio}
    if oriented:
        result["media_type"] = (
            "video/webm"
            if container == "matroska,webm"
            and any(s.get("codec_name") in {"vp8", "vp9", "av1"} for s in streams)
            else "video/x-matroska"
            if container == "matroska,webm"
            else "video/mp4"
            if "mp4" in container
            else "video/quicktime"
            if "mov" in container
            else "application/octet-stream"
        )
    return result


async def upload(file):
    async with _upload_lock:
        await asyncio.to_thread(cleanup)
        root().mkdir(parents=True, exist_ok=True)
        if sum(1 for path in root().iterdir() if path.is_dir()) >= MAX_SESSIONS:
            raise ValueError(
                "Remove an earlier upload or wait for it to expire before adding another."
            )
        ident = str(uuid4())
        target = folder(ident)
        target.mkdir()
        _active.add(ident)
        try:
            size = 0
            with (target / "source").open("wb") as output:
                while data := await file.read(1024**2):
                    size += len(data)
                    if size > MAX_UPLOAD:
                        raise ValueError("Choose a file under 100 MiB.")
                    await asyncio.to_thread(output.write, data)
            if not size:
                raise ValueError("Choose a non-empty file.")
            info = await probe(target / "source")
            info.update(
                id=ident,
                name=(file.filename or "media").replace("\\", "/").split("/")[-1][:200],
                size=size,
            )
            _write(target, info)
            return info
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
        finally:
            _active.discard(ident)


def allowed(info, format):
    kind = FORMATS[format][4]
    return (
        (kind == "audio" and info["audio"])
        or (kind == "image" and info["kind"] != "audio")
        or (kind in ("video", "animation") and info["kind"] in ("video", "animation"))
    )


def arguments(info, options):
    _, _, encoder, muxer, kind = FORMATS[options.format]
    args = [
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        DEMUXERS,
        "-i",
        str(folder(info["id"]) / "source"),
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-threads",
        "2",
        "-filter_threads",
        "1",
        "-filter_complex_threads",
        "1",
    ]
    start, length = trim_range(info, options)
    if start:
        index = args.index("-i")
        args[index:index] = ["-ss", f"{start:.6f}"]
    if (
        kind != "image"
        and length is not None
        and (options.trim_start or options.trim_end is not None or options.format == "gif")
    ):
        args += ["-t", f"{length:.6f}"]
    if kind == "audio":
        args += ["-map", "0:a:0", "-vn", "-c:a", encoder]
        if options.format == "mp3":
            args += ["-ar", "44100"]
        if options.format in ("mp3", "ogg"):
            args += ["-b:a", f"{options.bitrate}k"]
    else:
        edge = options.max_edge
        scale = (
            f"scale='min(iw,{edge})':'min(ih,{edge})':force_original_aspect_ratio=decrease"
            if edge
            else "null"
        )
        args += ["-map", "0:V:0", "-c:v", encoder]
        if kind == "image":
            args += ["-an", "-frames:v", "1", "-vf", scale]
            if options.format == "jpeg":
                args += ["-q:v", {"small": "8", "balanced": "4", "high": "2"}[options.quality]]
            if options.format == "webp":
                args += [
                    "-quality",
                    {"small": "60", "balanced": "80", "high": "95"}[options.quality],
                ]
        elif kind == "animation":
            # Palette generation and use improve GIF color quality in a single pass.
            args += [
                "-an",
                "-filter_complex",
                f"[0:V:0]fps={options.fps},{scale},split[a][b];[a]palettegen[p];[b][p]paletteuse[v]",
                "-map",
                "[v]",
                "-loop",
                "0",
            ]
            # The complex filter supplies the output stream instead of the direct map.
            index = args.index("-map")
            del args[index : index + 2]
        else:
            args += [
                "-vf",
                scale + ",pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                {"small": "32", "balanced": "24", "high": "18"}[options.quality],
            ]
            if info["audio"]:
                args += [
                    "-map",
                    "0:a:0",
                    "-c:a",
                    "aac" if options.format == "mp4" else "libopus",
                    "-b:a",
                    f"{options.bitrate}k",
                ]
            else:
                args += ["-an"]
            args += (
                ["-preset", "fast", "-movflags", "+faststart"]
                if options.format == "mp4"
                else ["-b:v", "0", "-deadline", "good", "-cpu-used", "4"]
            )
    args += ["-fs", str(MAX_OUTPUT), "-f", muxer, str(folder(info["id"]) / "output.tmp")]
    return args


async def convert(ident, options, progress):
    ident = str(ident)
    if ident in _active:
        raise ValueError("This conversion is already running.")
    info = load(ident)
    if not allowed(info, options.format):
        raise ValueError("Choose an output format suitable for this file.")
    _active.add(ident)
    target = folder(ident)
    temporary = target / "output.tmp"
    try:
        available = await asyncio.to_thread(config)
        if not any(
            row["id"] == options.format and row["available"] for row in available["formats"]
        ):
            raise RuntimeError("This output format is unavailable in the installed FFmpeg build.")
        async with media_ffmpeg.slots:
            _, duration = trim_range(info, options)
            progress(None)
            encoders, muxers = await asyncio.to_thread(media_ffmpeg.inventory)
            if options.format == "webp" and not ("libwebp" in encoders and "image2" in muxers):
                # Decode one frame with FFmpeg; resize and encode using installed Pillow.
                # A child process keeps cancellation and time limits effective during encoding.
                intermediate = target / "webp-frame.png"
                try:
                    extraction = arguments(
                        info, options.model_copy(update={"format": "png", "max_edge": 0})
                    )
                    extraction[-1] = str(intermediate)
                    await media_ffmpeg.run(extraction, timeout=600)
                    await media_ffmpeg.run_process(
                        sys.executable,
                        [
                            str(Path(__file__).with_name("webp_export_worker.py")),
                            str(intermediate),
                            str(temporary),
                            str({"small": 60, "balanced": 80, "high": 95}[options.quality]),
                            str(options.max_edge),
                        ],
                        timeout=120,
                    )
                finally:
                    intermediate.unlink(missing_ok=True)
            else:
                await media_ffmpeg.run(
                    arguments(info, options),
                    lambda seconds: progress(
                        min(99, round(100 * seconds / duration)) if duration else None
                    ),
                    timeout=600,
                )
            size = temporary.stat().st_size
            if not 0 < size < MAX_OUTPUT:
                raise RuntimeError(
                    "The converted file is too large or empty. Choose a smaller size or quality."
                )
            temporary.replace(target / "output")
            title = (
                re.sub(r"[^a-z0-9]+", "-", Path(info["name"]).stem.lower()).strip("-")[:60]
                or "converted-media"
            )
            result = {
                "format": options.format,
                "filename": title + "." + FORMATS[options.format][0],
                "size": size,
                "download_url": f"/api/studio/converter/{ident}/download",
            }
            info["result"] = result
            _write(target, info)
            return result
    finally:
        temporary.unlink(missing_ok=True)
        _active.discard(ident)


def download(ident):
    info = load(ident)
    result = info.get("result")
    target = folder(ident) / "output"
    if not result or target.is_symlink() or not target.is_file():
        raise FileNotFoundError("Converted file is unavailable")
    return target, result["filename"], FORMATS[result["format"]][1]


def delete(ident):
    if str(ident) in _active:
        raise ValueError("Wait for conversion to stop before removing the file.")
    shutil.rmtree(folder(ident), ignore_errors=True)

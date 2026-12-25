"""Temporary local media conversions. Uploaded names never form filesystem paths."""

import asyncio
import json
import logging
import math
import re
import shutil
import tempfile
import time
import sys
import zipfile
from contextlib import suppress
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal
from app.config import settings
from app.services.media import ffmpeg as media_ffmpeg
from app.services.media import image_metadata
from app.services.media import media_details
from PIL import Image, features

logger = logging.getLogger(__name__)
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
    "pdf": ("pdf", "application/pdf", None, None, "document"),
}
TARGET_FORMATS = {"jpeg", "webp", "mp4", "webm", "pdf"}
# Settings from the best quality to the smallest file. FFmpeg's JPEG scale is inverted.
JPEG_QUALITY = {"small": 8, "balanced": 4, "high": 2}
WEBP_QUALITY = {"small": 60, "balanced": 80, "high": 95}
PDF_IMAGE_QUALITY = {"small": 60, "balanced": 82, "high": 95}
IMAGE_QUALITIES = {"jpeg": tuple(range(2, 32)), "webp": tuple(range(95, 4, -5))}
MIN_VIDEO_BITRATE = 60_000
VIDEO_ATTEMPTS = 3
MAX_FRAMES = 120
MAX_FRAME_PIXELS = 500_000_000  # all exported frames together
_active = set()
_upload_lock = asyncio.Lock()


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[
        "png", "jpeg", "webp", "tiff", "wav", "mp3", "flac", "ogg", "mp4", "webm", "gif", "pdf"
    ]
    quality: Literal["small", "balanced", "high"] = "balanced"
    max_edge: Literal[0, 640, 1280, 1920, 2560, 3840] = 0
    bitrate: Literal[128, 192, 320] = 192
    fps: Literal[8, 12, 24] = 12
    # Resolution of images made from PDF pages.
    dpi: Literal[72, 150, 300] = 150
    gif_seconds: int = Field(default=10, ge=1, le=30)
    trim_start: float = Field(default=0, ge=0, le=1800, allow_inf_nan=False)
    trim_end: float | None = Field(default=None, gt=0, le=1800, allow_inf_nan=False)
    # Seconds between the images taken from a video; 0 takes a single one.
    frame_every: Literal[0, 1, 2, 5, 10, 30, 60] = 0
    # Largest acceptable result in MiB. It replaces the quality setting.
    target_mb: float | None = Field(default=None, ge=0.05, le=200, allow_inf_nan=False)

    @model_validator(mode="after")
    def valid_trim_order(self):
        if self.trim_end is not None and self.trim_end <= self.trim_start:
            raise ValueError("Trim end must be after trim start")
        if self.target_mb is not None and self.format not in TARGET_FORMATS:
            raise ValueError("This format does not support a target size")
        return self


class TrimRangeError(ValueError):
    pass


class TargetSizeError(ValueError):
    pass


class FrameLimitError(ValueError):
    pass


class ConversionBusy(ValueError):
    pass


def trim_range(info, options):
    if info["kind"] in ("image", "document"):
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
                    key == "pdf"
                    or (value[2] in encoders and value[3] in muxers)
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


async def _ffprobe(source, entries):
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
        entries,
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
        return json.loads(data)
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def probe_colors(source):
    """How the first video stream says its colors are encoded."""
    entries = "stream=height,pix_fmt,color_space,color_primaries,color_transfer:stream_disposition=attached_pic"
    streams = (await _ffprobe(source, entries)).get("streams", [])
    return next(s for s in streams if s.get("height") and not s["disposition"]["attached_pic"])


def color_labels(stream):
    """The matrix, primaries and transfer of a video, completed when some are missing.

    A video without a label is read as browsers read it, by its height.
    """
    matrix = stream.get("color_space")
    if matrix not in ("bt709", "smpte170m", "bt470bg", "bt2020nc"):
        matrix = "smpte170m" if stream["height"] < 720 else "bt709"
    usual = {"bt470bg": ("bt470bg", "smpte170m"), "bt2020nc": ("bt2020", "bt2020-10")}
    names = zip(("color_primaries", "color_transfer"), usual.get(matrix, (matrix, matrix)))
    given = [
        default if stream.get(name) in (None, "unknown", "reserved") else stream[name]
        for name, default in names
    ]
    return (matrix, *given)


def label_filter(stream, *, video=False):
    """Name the colors of the frames before any other filter.

    FFmpeg and browsers guess differently when a video has no label, and the
    guess changes with its height. `video` is True when the result is a video.
    """
    if stream is None or stream.get("pix_fmt", "").startswith(
        ("rgb", "bgr", "gbr", "pal", "argb", "abgr")
    ):
        # Animations hold RGB pixels, which need a matrix only inside a video.
        if stream is None or not video:
            return "null"
        convert, labels = (
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,",
            ("bt709",) * 3,
        )
    else:
        convert, labels = "", color_labels(stream)
    return convert + "setparams=colorspace={}:color_primaries={}:color_trc={}".format(*labels)


def picture_options(filters, extension):
    """Options for an image taken from a video, whose matrix may not be the one images use."""
    # An explicit scale step reads the label; an automatic conversion does not.
    filters = [*filters, "scale", "format=rgb24"]
    if extension in ("jpg", "jpeg"):
        filters += ["scale=out_color_matrix=smpte170m:out_range=pc", "format=yuvj420p"]
    elif extension == "webp":
        filters += ["scale=out_color_matrix=smpte170m:out_range=tv", "format=yuv420p"]
    return ["-vf", ",".join(filters)]


async def probe(source, *, oriented=False):
    value = await _ffprobe(
        source,
        "format=duration,format_name:stream=codec_type,codec_name,width,height,duration:stream_disposition=attached_pic:stream_side_data=rotation",
    )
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
    if not oriented:
        # Converted files hold one sound track and no subtitles: say so before converting.
        types = [s.get("codec_type") for s in streams]
        result.update(audio_tracks=types.count("audio"), subtitle_tracks=types.count("subtitle"))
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


async def _pdf_worker(*arguments, progress=None, timeout=120):
    worker = str(Path(__file__).with_name("pdf_worker.py"))
    await media_ffmpeg.run_process(
        sys.executable, ["-I", worker, *map(str, arguments)], progress=progress, timeout=timeout
    )


def _is_pdf(source):
    with source.open("rb") as file:
        return file.read(5) == b"%PDF-"


async def _inspect_pdf(source):
    details = source.with_name("pdf.json")
    try:
        await _pdf_worker("info", source, details, timeout=20)
        value = json.loads(details.read_text())
    except (RuntimeError, TimeoutError) as exc:
        raise ValueError("This PDF could not be read.") from exc
    finally:
        details.unlink(missing_ok=True)
    return {"kind": "document", "duration": 0, "audio": False, **value}


async def _compress_pdf(source, temporary, options):
    limit = None if options.target_mb is None else int(options.target_mb * 1024**2)
    limits = [] if limit is None else [limit]
    await _pdf_worker("compress", source, temporary, options.quality, *limits, timeout=600)
    if limit is not None and temporary.stat().st_size > limit:
        raise TargetSizeError("The target size is too small for this PDF")


async def _details(source, info):
    """Hidden information in the file. Unreadable tags never block an upload."""
    try:
        if info["kind"] == "document":
            return media_details.from_pdf(info.pop("metadata"))
        if info["kind"] == "image":
            return await asyncio.to_thread(media_details.from_image, source)
        value = await _ffprobe(source, "format_tags:stream_tags")
        tags = {}
        for part in [*value.get("streams", []), value.get("format", {})]:
            tags.update(part.get("tags", {}))
        return media_details.from_tags(tags)
    except Exception as exc:
        logger.info("The file details could not be read: %s", exc)
        return []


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
            source = target / "source"
            info = await (_inspect_pdf(source) if _is_pdf(source) else probe(source))
            info.update(
                id=ident,
                name=(file.filename or "media").replace("\\", "/").split("/")[-1][:200],
                size=size,
                details=await _details(source, info),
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
        or (kind == "document" and info["kind"] in ("image", "document"))
        or (kind in ("video", "animation") and info["kind"] in ("video", "animation"))
    )


def target_bitrates(info, options, limit):
    """Split a file size limit between video and audio, in bits per second."""
    _, length = trim_range(info, options)
    if not length:
        raise TargetSizeError("The duration of this file is unknown")
    # Leave room for the container. Never spend more than the source did.
    total = min(limit * 0.96, info["size"]) * 8 / length
    audio = 0
    if info["audio"]:
        audio = int(max(32_000, min(options.bitrate * 1000, total * 0.2)))
    video = int(total - audio)
    if video < MIN_VIDEO_BITRATE:
        raise TargetSizeError("The target size is too small for this video")
    return video, audio


# Filters that turn a photo upright, by its EXIF orientation.
UPRIGHT = {
    2: "hflip",
    3: "hflip,vflip",
    4: "vflip",
    5: "transpose=cclock_flip",
    6: "transpose=clock",
    7: "transpose=clock_flip",
    8: "transpose=cclock",
}


def _orientation(source):
    try:
        with Image.open(source, formats=("JPEG", "PNG", "WEBP", "TIFF")) as image:
            return image.getexif().get(0x0112, 1)
    except Exception:  # The picture is converted as it is.
        return 1


def arguments(info, options, *, image_quality=None, bitrates=None):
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
    if info["kind"] == "image":
        # FFmpeg versions differ in the photo formats whose orientation they apply.
        index = args.index("-i")
        args[index:index] = ["-noautorotate"]
    start, length = trim_range(info, options)
    if start:
        index = args.index("-i")
        args[index:index] = ["-ss", f"{start:.6f}"]
    frames = takes_frames(info, options)
    if (
        (kind != "image" or frames)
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
        label = label_filter(info.get("colors"), video=kind == "video")
        edge = options.max_edge
        scale = (
            f"scale='min(iw,{edge})':'min(ih,{edge})':force_original_aspect_ratio=decrease"
            if edge
            else "null"
        )
        scale = f"{label},{scale}"
        if info["kind"] == "image":
            turn = UPRIGHT.get(info.get("orientation"), "null")
            # Newer versions would otherwise write the old orientation again.
            scale = f"sidedata=mode=delete:type=DISPLAYMATRIX,{turn},{scale}"
        args += ["-map", "0:V:0", "-c:v", encoder]
        if kind == "image":
            if frames:
                # The first frame, then the next one after each interval.
                chosen = (
                    f"isnan(prev_selected_t)+gte(t-prev_selected_t,{options.frame_every}-0.001)"
                )
                args += ["-an", "-fps_mode", "vfr"]
                scale = f"select='{chosen}',{scale}"
            else:
                args += ["-an", "-frames:v", "1"]
            if info["kind"] == "video":
                args += picture_options([scale], options.format)
            else:
                args += ["-vf", scale]
            if options.format == "jpeg":
                args += ["-q:v", str(image_quality or JPEG_QUALITY[options.quality])]
            if options.format == "webp":
                args += ["-quality", str(image_quality or WEBP_QUALITY[options.quality])]
        elif kind == "animation":
            # Palette generation and use improve GIF color quality in a single pass.
            args += [
                "-an",
                "-filter_complex",
                f"[0:V:0]fps={options.fps},{scale},scale,format=bgra,split[a][b];[a]palettegen[p];[b][p]paletteuse[v]",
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
            ]
            if bitrates:
                rate = bitrates[0]
                args += ["-b:v", str(rate), "-maxrate", str(rate * 3 // 2)]
                args += ["-bufsize", str(rate * 2)]
            else:
                args += ["-crf", {"small": "32", "balanced": "24", "high": "18"}[options.quality]]
            if info["audio"]:
                args += [
                    "-map",
                    "0:a:0",
                    "-c:a",
                    "aac" if options.format == "mp4" else "libopus",
                    "-b:a",
                    str(bitrates[1]) if bitrates else f"{options.bitrate}k",
                ]
            else:
                args += ["-an"]
            args += (
                ["-preset", "fast", "-movflags", "+faststart"]
                if options.format == "mp4"
                else [
                    *([] if bitrates else ["-b:v", "0"]),
                    "-deadline",
                    "good",
                    "-cpu-used",
                    "4",
                ]
            )
    args += ["-fs", str(MAX_OUTPUT), "-f", muxer, str(folder(info["id"]) / "output.tmp")]
    return args


async def _encode_image(info, options, target, temporary):
    """Write a JPEG or WebP, in the best quality that fits the target size if there is one."""
    encoders, muxers = await asyncio.to_thread(media_ffmpeg.inventory)
    use_pillow = options.format == "webp" and not ("libwebp" in encoders and "image2" in muxers)
    # Decode one frame with FFmpeg; resize and encode using installed Pillow.
    # A child process keeps cancellation and time limits effective during encoding.
    intermediate = target / "webp-frame.png"

    async def encode(quality=None):
        if not use_pillow:
            await media_ffmpeg.run(arguments(info, options, image_quality=quality), timeout=600)
            return
        await media_ffmpeg.run_process(
            sys.executable,
            [
                str(Path(__file__).with_name("webp_export_worker.py")),
                str(intermediate),
                str(temporary),
                str(quality or WEBP_QUALITY[options.quality]),
                str(options.max_edge),
            ],
            timeout=120,
        )

    try:
        if use_pillow:
            extraction = arguments(
                info,
                options.model_copy(update={"format": "png", "max_edge": 0, "target_mb": None}),
            )
            extraction[-1] = str(intermediate)
            await media_ffmpeg.run(extraction, timeout=600)
        if options.target_mb is None:
            await encode()
            return
        limit = options.target_mb * 1024**2
        qualities = IMAGE_QUALITIES[options.format]
        low, high, encoded = 0, len(qualities), None
        while low < high:
            middle = (low + high) // 2
            await encode(qualities[middle])
            encoded = middle
            if temporary.stat().st_size <= limit:
                high = middle
            else:
                low = middle + 1
        if low == len(qualities):
            raise TargetSizeError("The target size is too small for this image")
        if encoded != low:
            await encode(qualities[low])
    finally:
        intermediate.unlink(missing_ok=True)


def takes_frames(info, options):
    return bool(
        options.frame_every
        and FORMATS[options.format][4] == "image"
        and info["kind"] in ("video", "animation")
    )


async def _export_frames(info, options, target, temporary, progress):
    """Save one image every few seconds of a video, together in a ZIP."""
    _, length = trim_range(info, options)
    if not length:
        raise FrameLimitError("The duration of this file is unknown")
    expected = math.floor(length / options.frame_every) + 1
    shrink = min(1, (options.max_edge or math.inf) / max(info["width"], info["height"], 1))
    pixels = expected * info["width"] * info["height"] * shrink * shrink
    if expected > MAX_FRAMES or pixels > MAX_FRAME_PIXELS:
        raise FrameLimitError("Too many frames")
    encoders, _ = await asyncio.to_thread(media_ffmpeg.inventory)
    use_pillow = options.format == "webp" and "libwebp" not in encoders
    written = options.model_copy(update={"format": "png"}) if use_pillow else options
    extension = FORMATS[options.format][0]
    with tempfile.TemporaryDirectory(prefix="frames-", dir=target) as name:
        frames = Path(name)
        command = arguments(info, written)
        command[-1] = str(frames / f"frame-%04d.{FORMATS[written.format][0]}")
        await media_ffmpeg.run(
            command,
            lambda seconds: progress(min(90, round(90 * seconds / length))),
            timeout=600,
        )
        images = sorted(frames.iterdir())
        if not images:
            raise RuntimeError("No frame was exported.")
        if use_pillow:
            for index, image in enumerate(images):
                images[index] = image.with_suffix(".webp")
                quality = str(WEBP_QUALITY[options.quality])
                worker = str(Path(__file__).with_name("webp_export_worker.py"))
                await media_ffmpeg.run_process(
                    sys.executable,
                    [worker, str(image), str(images[index]), quality, "0"],
                    timeout=60,
                )
                image.unlink()
        if sum(image.stat().st_size for image in images) > MAX_OUTPUT:
            raise FrameLimitError("The frames are too large")

        def pack():
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED) as archive:
                for number, image in enumerate(images):
                    seconds = round(options.trim_start + number * options.frame_every)
                    archive.write(
                        image, f"{number + 1:03}-{seconds // 60:02}m{seconds % 60:02}s.{extension}"
                    )

        await asyncio.to_thread(pack)


async def _encode_media(info, options, temporary, progress):
    """Run FFmpeg, lowering the video bitrate when the result misses the target size."""
    if options.target_mb is None:
        await media_ffmpeg.run(arguments(info, options), progress, timeout=600)
        return
    limit = options.target_mb * 1024**2
    budget = limit
    for _ in range(VIDEO_ATTEMPTS):
        bitrates = target_bitrates(info, options, budget)
        await media_ffmpeg.run(arguments(info, options, bitrates=bitrates), progress, timeout=600)
        size = temporary.stat().st_size
        if size <= limit:
            return
        # The encoder overshot: ask for less by the same proportion, with a margin.
        budget = min(budget, info["size"]) * limit / size * 0.95
    raise TargetSizeError("The target size is too small for this video")


async def convert(ident, options, progress):
    ident = str(ident)
    if ident in _active:
        raise ValueError("This conversion is already running.")
    info = load(ident)
    if not allowed(info, options.format):
        raise ValueError("Choose an output format suitable for this file.")
    if options.target_mb is not None and takes_frames(info, options):
        raise ValueError("Several frames do not support a target size.")
    if options.target_mb is not None and (info["kind"] == "document") != (options.format == "pdf"):
        raise ValueError("PDF pages and pictures saved as PDF do not support a target size.")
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
            if info["kind"] in ("video", "animation"):
                info["colors"] = await probe_colors(target / "source")
            if info["kind"] == "image":
                info["orientation"] = await asyncio.to_thread(_orientation, target / "source")
            if info["kind"] == "document" and options.format == "pdf":
                await _compress_pdf(target / "source", temporary, options)
            elif info["kind"] == "document":
                await _pdf_worker(
                    "render",
                    target / "source",
                    temporary,
                    options.format,
                    PDF_IMAGE_QUALITY[options.quality],
                    options.dpi,
                    MAX_OUTPUT,
                    progress=lambda pages: progress(min(99, round(100 * pages / info["pages"]))),
                    timeout=600,
                )
            elif options.format == "pdf":
                await _pdf_worker("build", temporary, target / "source")
            elif takes_frames(info, options):
                await _export_frames(info, options, target, temporary, progress)
            elif options.format in IMAGE_QUALITIES:
                await _encode_image(info, options, target, temporary)
            else:
                await _encode_media(
                    info,
                    options,
                    temporary,
                    lambda seconds: progress(
                        min(99, round(100 * seconds / duration)) if duration else None
                    ),
                )
            await asyncio.to_thread(image_metadata.strip, temporary)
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
            # PDF pages and video frames become a ZIP with one image each.
            zipped = takes_frames(info, options) or (
                info.get("pages", 1) > 1 and options.format != "pdf"
            )
            extension = "zip" if zipped else FORMATS[options.format][0]
            result = {
                "format": options.format,
                "filename": title + "." + extension,
                "size": size,
                "source_size": info["size"],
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
    if result["filename"].endswith(".zip"):
        return target, result["filename"], "application/zip"
    return target, result["filename"], FORMATS[result["format"]][1]


async def combine(idents):
    """Put uploaded images, in the given order, into one PDF. The caller deletes its folder."""
    idents = [str(ident) for ident in idents]
    infos = [await asyncio.to_thread(load, ident) for ident in idents]
    if any(info["kind"] != "image" for info in infos):
        raise ValueError("Only images can be combined into a PDF.")
    if _active.intersection(idents):
        raise ConversionBusy("Wait for conversions to finish.")
    _active.update(idents)
    directory = Path(tempfile.mkdtemp(prefix="realopen-converter-pdf-"))
    try:
        output = directory / "images.pdf"
        async with media_ffmpeg.slots:
            await _pdf_worker("build", output, *(folder(ident) / "source" for ident in idents))
        if not 0 < output.stat().st_size < MAX_OUTPUT:
            raise RuntimeError("The PDF is too large or empty.")
        return output
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    finally:
        _active.difference_update(idents)


def delete(ident):
    if str(ident) in _active:
        raise ValueError("Wait for conversion to stop before removing the file.")
    shutil.rmtree(folder(ident), ignore_errors=True)

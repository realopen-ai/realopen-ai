"""Persistent Studio videos and non-destructive, bounded FFmpeg editing."""

import asyncio
import json
import math
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import settings
from app.services.media import converter as media_converter, ffmpeg as media_ffmpeg, studio_audio
from app.services.video import captions
from app.services.video.captions import Options as CaptionOptions

MAX_SIZE = 512 * 1024**2


class Crop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=1, allow_inf_nan=False)
    height: float = Field(gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def bounds(self):
        if self.x + self.width > 1.000001 or self.y + self.height > 1.000001:
            raise ValueError("Crop must remain inside the video")
        return self


class Color(BaseModel):
    """Adjustments with the meaning of the CSS filters used by the preview."""

    model_config = ConfigDict(extra="forbid")
    brightness: float = Field(default=1, ge=0.5, le=1.5, allow_inf_nan=False)
    contrast: float = Field(default=1, ge=0.5, le=1.5, allow_inf_nan=False)
    saturation: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)

    def filters(self, labels):
        """The same arithmetic as brightness(), contrast() and saturate() in CSS."""
        if self.brightness == self.contrast == self.saturation == 1:
            return []
        matrix, primaries, transfer = labels
        filters = [f"scale=in_color_matrix={matrix}", "format=gbrp"]
        if self.brightness != 1 or self.contrast != 1:
            level = f"(min(val*{self.brightness},255)-127.5)*{self.contrast}+127.5"
            filters.append("lutrgb=" + ":".join(f"{c}='clip({level},0,255)'" for c in "rgb"))
        if self.saturation != 1:
            weights = {"r": 0.213, "g": 0.715, "b": 0.072}
            mix = [
                f"{out}{into}={weight * (1 - self.saturation) + (out == into) * self.saturation:.5f}"
                for out in weights
                for into, weight in weights.items()
            ]
            filters.append("colorchannelmixer=" + ":".join(mix))
        # Browsers ignore labels that are incomplete, so all of them are written.
        return [
            *filters,
            f"scale=out_color_matrix={matrix}:out_range=tv",
            "format=yuv420p",
            f"setparams=colorspace={matrix}:color_primaries={primaries}:color_trc={transfer}:range=tv",
        ]


Strength = Literal["off", "light", "strong"]
# hqdn3d is fast enough for long videos, unlike nlmeans. Its default strength hardly
# changes real noise. More sharpening than this draws halos around edges.
DENOISE = {"light": "hqdn3d=8:6:12:9", "strong": "hqdn3d=16:12:24:18"}
SHARPEN = {"light": "unsharp=5:5:0.5:5:5:0", "strong": "unsharp=5:5:1.1:5:5:0"}


class EditOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: float = Field(default=0, ge=0, le=1800, allow_inf_nan=False)
    end: float | None = Field(default=None, gt=0, le=1800, allow_inf_nan=False)
    crop: Crop | None = None
    speed: Literal[0.5, 1, 1.5, 2] = 1
    audio: Literal["keep", "mute", "replace"] = "keep"
    audio_clip_id: UUID | None = None
    audio_upload_id: UUID | None = None
    quality: Literal["balanced", "high"] = "high"
    scale: Literal["original", "720p"] = "original"
    captions: CaptionOptions | None = None
    color: Color | None = None
    denoise: Strength = "off"
    sharpen: Strength = "off"

    @model_validator(mode="after")
    def valid(self):
        if self.end is not None and self.end <= self.start:
            raise ValueError("End must be after start")
        references = int(self.audio_clip_id is not None) + int(self.audio_upload_id is not None)
        if (self.audio == "replace" and references != 1) or (
            self.audio != "replace" and references
        ):
            raise ValueError("Choose exactly one replacement audio source")
        return self


def root():
    return settings.get_data_dir() / "studio-video"


def folder(ident):
    base = root().resolve()
    path = base / str(UUID(str(ident)))
    if path.is_symlink() or path.resolve().parent != base:
        raise ValueError("Invalid video asset")
    return path


def file(ident, name="media"):
    if name not in {"media", "poster.jpg", "source.png"}:
        raise ValueError("Invalid video file")
    path = folder(ident) / name
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError("Video file is unavailable")
    return path


def detail(ident):
    path = folder(ident) / "asset.json"
    if path.is_symlink():
        raise ValueError("Invalid video metadata")
    value = json.loads(path.read_text())
    key = str(UUID(str(ident)))
    if (
        not isinstance(value, dict)
        or value.get("id") != key
        or not isinstance(value.get("name"), str)
        or value.get("origin") not in {"upload", "generated", "edit"}
        or not isinstance(value.get("audio"), bool)
        or not isinstance(value.get("recipe"), dict)
        or not isinstance(value.get("created_at"), str)
        or type(value.get("size")) is not int
        or value["size"] <= 0
        or value.get("media_url") != f"/api/studio/video/assets/{key}/media"
        or value.get("thumbnail_url") != f"/api/studio/video/assets/{key}/thumbnail"
        or value.get("media_type")
        not in {
            "video/mp4",
            "video/webm",
            "video/quicktime",
            "video/x-matroska",
            "application/octet-stream",
        }
        or any(
            type(value.get(field)) not in (int, float)
            or not math.isfinite(value[field])
            or value[field] <= 0
            for field in ("width", "height", "duration")
        )
    ):
        raise ValueError("Invalid video metadata")
    datetime.fromisoformat(value["created_at"])
    file(key)
    return value


def history(offset=0):
    records = []
    if root().is_dir():
        for path in root().iterdir():
            try:
                records.append(detail(path.name))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    records.sort(key=lambda row: (row["created_at"], row["id"]), reverse=True)
    return {"items": records[offset : offset + 24], "more": len(records) > offset + 24}


async def publish(
    source, *, name="Video", origin="upload", recipe=None, source_image=None, media_type="video/mp4"
):
    info = await media_converter.probe(source, oriented=True)
    if (
        info["kind"] != "video"
        or info["duration"] <= 0
        or min(info["width"], info["height"]) < 2
        or source.stat().st_size > MAX_SIZE
    ):
        raise ValueError("Choose a video up to 30 minutes long")
    ident = str(uuid4())
    root().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=root()) as directory:
        staged = Path(directory) / "asset"
        staged.mkdir()
        await asyncio.to_thread(shutil.copyfile, source, staged / "media")
        label = media_converter.label_filter(
            await media_converter.probe_colors(staged / "media"), video=False
        )
        await media_ffmpeg.run(
            [
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                media_converter.DEMUXERS,
                "-i",
                str(staged / "media"),
                "-map",
                "0:V:0",
                "-frames:v",
                "1",
                *media_converter.picture_options(
                    [label, "scale=384:240:force_original_aspect_ratio=decrease"], "jpg"
                ),
                "-threads",
                "1",
                str(staged / "poster.jpg"),
            ],
            timeout=30,
        )
        if source_image:
            (staged / "source.png").write_bytes(source_image)
        value = {
            "id": ident,
            "name": name[:160],
            "origin": origin,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **{field: info[field] for field in ("width", "height", "duration", "audio")},
            "media_type": info.get("media_type", media_type),
            "size": (staged / "media").stat().st_size,
            "recipe": recipe or {},
            "media_url": f"/api/studio/video/assets/{ident}/media",
            "thumbnail_url": f"/api/studio/video/assets/{ident}/thumbnail",
        }
        (staged / "asset.json").write_text(json.dumps(value))
        staged.replace(folder(ident))
    return value


async def import_upload(upload):
    info = await media_converter.upload(upload)
    try:
        if info["kind"] != "video":
            raise ValueError("Choose a video file")
        mime = (
            upload.content_type
            if upload.content_type
            in {"video/mp4", "video/webm", "video/quicktime", "video/x-matroska"}
            else "application/octet-stream"
        )
        return await publish(
            media_converter.folder(info["id"]) / "source", name=info["name"], media_type=mime
        )
    finally:
        await asyncio.to_thread(shutil.rmtree, media_converter.folder(info["id"]), True)


def delete(ident):
    detail(ident)
    # Never follow an asset symlink or remove arbitrary user-supplied paths.
    shutil.rmtree(folder(ident))


def edit_arguments(
    source, info, options, destination, replacement=None, subtitle_file=None, colors=None
):
    end = min(options.end or info["duration"], info["duration"])
    if options.start >= end:
        raise ValueError("Trim range is outside the video")
    duration = (end - options.start) / options.speed
    filters = [media_converter.label_filter(colors, video=True)]
    if options.crop:
        crop = options.crop
        width = max(2, int(info["width"] * crop.width) // 2 * 2)
        height = max(2, int(info["height"] * crop.height) // 2 * 2)
        x = min(int(info["width"] * crop.x) // 2 * 2, info["width"] - width)
        y = min(int(info["height"] * crop.y) // 2 * 2, info["height"] - height)
        filters.append(f"crop={width}:{height}:{x}:{y}")
    if options.denoise != "off":
        filters.append(DENOISE[options.denoise])
    filters.append(f"setpts=(PTS-STARTPTS)/{options.speed}")
    if options.scale == "720p":
        filters.append("scale=-2:720:flags=lanczos")
    filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
    if options.sharpen != "off":
        # After resizing, which softens the picture.
        filters.append(SHARPEN[options.sharpen])
    if options.color:
        filters.extend(options.color.filters(media_converter.color_labels(colors)))
    if options.captions and options.captions.mode == "burn":
        filters.append("ass=filename=captions.ass")
    arguments = [
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        media_converter.DEMUXERS,
        "-ss",
        str(options.start),
        "-t",
        str(end - options.start),
        "-i",
        str(source),
    ]
    if replacement:
        arguments += [
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            media_converter.DEMUXERS,
            "-i",
            str(replacement),
        ]
    if subtitle_file is not None:
        arguments += [
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "srt",
            "-i",
            str(subtitle_file),
        ]
    arguments += [
        "-map",
        "0:V:0",
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "18" if options.quality == "high" else "24",
        "-pix_fmt",
        "yuv420p",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-threads",
        "2",
        "-filter_threads",
        "1",
    ]
    if replacement:
        arguments += [
            "-map",
            "1:a:0",
            "-af",
            f"atrim=duration={duration},asetpts=PTS-STARTPTS,apad",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ]
    elif options.audio == "keep" and info["audio"]:
        arguments += [
            "-map",
            "0:a:0",
            "-af",
            f"asetpts=PTS-STARTPTS,atempo={options.speed}",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ]
    else:
        arguments += ["-an"]
    if subtitle_file is not None:
        arguments += [
            "-map",
            "2:s:0" if replacement else "1:s:0",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=und",
            "-metadata:s:s:0",
            "title=Subtitles",
            "-disposition:s:0",
            "default",
        ]
    arguments += [
        "-t",
        str(duration),
        "-fs",
        str(MAX_SIZE),
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(destination),
    ]
    return arguments, duration


async def edit(ident, options, progress=None):
    info = detail(ident)
    async with media_ffmpeg.slots:
        with tempfile.TemporaryDirectory(prefix="studio-video-edit-") as directory:
            staging = Path(directory)
            replacement = None
            if options.audio_clip_id:
                replacement = staging / "replacement.wav"
                replacement.write_bytes(studio_audio.read(options.audio_clip_id))
            elif options.audio_upload_id:
                audio = media_converter.load(options.audio_upload_id)
                if not audio["audio"]:
                    raise ValueError("Replacement file has no audio")
                replacement = staging / "replacement"
                await asyncio.to_thread(
                    shutil.copyfile,
                    media_converter.folder(options.audio_upload_id) / "source",
                    replacement,
                )
            subtitle_file = None
            caption_cues = None
            extra = {}
            if options.captions:
                caption_cues = captions.transform(
                    options.captions, info["duration"], options.start, options.end, options.speed
                )
                encoder = captions.executable(options.captions.mode)
                if encoder is None:
                    raise ValueError(
                        "This FFmpeg installation does not support the selected caption export"
                    )
                extra = {"executable": encoder, "cwd": staging}
                if options.captions.mode == "soft":
                    subtitle_file = staging / "captions.srt"
                    captions.write_srt(
                        subtitle_file,
                        caption_cues,
                        (min(options.end or info["duration"], info["duration"]) - options.start)
                        / options.speed,
                    )
                else:
                    width, height = info["width"], info["height"]
                    if options.crop:
                        width = max(2, int(width * options.crop.width) // 2 * 2)
                        height = max(2, int(height * options.crop.height) // 2 * 2)
                    captions.write_ass(
                        staging / "captions.ass",
                        caption_cues,
                        options.captions.style,
                        width / height,
                    )
            destination = staging / "output.mp4"
            colors = await media_converter.probe_colors(file(ident))
            arguments, duration = edit_arguments(
                file(ident), info, options, destination, replacement, subtitle_file, colors
            )
            await media_ffmpeg.run(
                arguments,
                lambda seconds: progress(min(99, seconds / duration * 100)) if progress else None,
                timeout=900,
                **extra,
            )
            exported = await media_converter.probe(destination)
            if destination.stat().st_size >= MAX_SIZE or abs(exported["duration"] - duration) > max(
                0.25, duration * 0.02
            ):
                raise ValueError(
                    "The exported video is incomplete. Try a shorter clip or balanced quality."
                )
            return await publish(
                destination,
                name=info["name"],
                origin="edit",
                recipe={
                    "source_id": str(ident),
                    **options.model_dump(mode="json"),
                    **(
                        {
                            "captions": {
                                **options.captions.model_dump(mode="json"),
                                "cues": caption_cues,
                            }
                        }
                        if options.captions
                        else {}
                    ),
                },
            )


async def clean_up_preview(ident, position, denoise="off", sharpen="off"):
    """One frame as the export will show it, without cropping or resizing."""
    info = detail(ident)
    if not math.isfinite(position) or not 0 <= position <= info["duration"]:
        raise ValueError("Choose a frame inside the video")
    # Noise reduction also compares neighbouring frames, so it needs a few of them.
    start = max(0, min(position, info["duration"] - 0.1) - 0.5)
    async with media_ffmpeg.slots:
        with tempfile.TemporaryDirectory(prefix="studio-video-frame-") as directory:
            target = Path(directory) / "frame.jpg"
            filters = [
                media_converter.label_filter(await media_converter.probe_colors(file(ident))),
            ]
            if denoise != "off":
                filters.append(DENOISE[denoise])
            if sharpen != "off":
                filters.append(SHARPEN[sharpen])
            await media_ffmpeg.run(
                [
                    "-protocol_whitelist",
                    "file,pipe",
                    "-format_whitelist",
                    media_converter.DEMUXERS,
                    "-ss",
                    str(start),
                    "-t",
                    str(max(position - start, 0) + 0.001),
                    "-i",
                    str(file(ident)),
                    "-map",
                    "0:V:0",
                    *media_converter.picture_options(filters, "jpeg"),
                    "-update",
                    "1",
                    "-threads",
                    "1",
                    str(target),
                ],
                timeout=30,
            )
            return target.read_bytes()


async def extract_frame(ident, position, format="png"):
    info = detail(ident)
    if (
        not math.isfinite(position)
        or not 0 <= position < info["duration"]
        or format not in {"png", "jpeg"}
    ):
        raise ValueError("Choose a frame inside the video")
    async with media_ffmpeg.slots:
        with tempfile.TemporaryDirectory(prefix="studio-video-frame-") as directory:
            target = Path(directory) / ("frame.png" if format == "png" else "frame.jpg")
            label = media_converter.label_filter(await media_converter.probe_colors(file(ident)))
            picture = media_converter.picture_options([label], format)
            await media_ffmpeg.run(
                [
                    "-protocol_whitelist",
                    "file,pipe",
                    "-format_whitelist",
                    media_converter.DEMUXERS,
                    "-ss",
                    str(position),
                    "-i",
                    str(file(ident)),
                    "-map",
                    "0:V:0",
                    "-frames:v",
                    "1",
                    *picture,
                    "-threads",
                    "1",
                    str(target),
                ],
                timeout=30,
            )
            if not target.exists():
                # A seek inside the final frame's display interval has no later PTS.
                # Keep the last decoded frame from a short window without buffering video.
                start = max(0, position - 1)
                await media_ffmpeg.run(
                    [
                        "-protocol_whitelist",
                        "file,pipe",
                        "-format_whitelist",
                        media_converter.DEMUXERS,
                        "-ss",
                        str(start),
                        "-t",
                        str(position - start + 0.001),
                        "-i",
                        str(file(ident)),
                        "-map",
                        "0:V:0",
                        *picture,
                        "-update",
                        "1",
                        "-threads",
                        "1",
                        str(target),
                    ],
                    timeout=30,
                )
            return target.read_bytes()

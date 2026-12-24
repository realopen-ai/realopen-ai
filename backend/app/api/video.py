"""Persistent Studio videos, editing jobs and model readiness."""

import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.converter import UploadLimitRoute
from app.core.request_limits import ImageBodyRoute
from app.services.video.schemas import Generate
from app.config import settings
from app.services.media import ffmpeg as media_ffmpeg
from app.services.video import (
    generation as video_generation,
    studio as studio_video,
    jobs as video_jobs,
    runtime as video_runtime,
)


class VideoRoute(ImageBodyRoute, UploadLimitRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def bounded(request):
            limit = (
                8 * 1024**2
                if request.url.path.endswith("/edit")
                else 2 * 1024**2
                if request.url.path.endswith("/subtitles/import")
                else None
            )
            if request.method == "POST" and limit:
                length = request.headers.get("content-length")
                if length is not None:
                    try:
                        size = int(length)
                    except ValueError:
                        raise HTTPException(400, "Invalid caption request size.") from None
                    if not 0 <= size <= limit:
                        raise HTTPException(413, "Caption request is too large.")
                receive = request._receive
                total = 0

                async def counted():
                    nonlocal total
                    message = await receive()
                    total += len(message.get("body", b""))
                    if total > limit:
                        raise HTTPException(413, "Caption request is too large.")
                    return message

                request._receive = counted
            return await handler(request)

        return bounded


router = APIRouter(prefix="/studio/video", tags=["studio"], route_class=VideoRoute)


class Continue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: UUID
    prompt: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    seconds: int = Field(default=2, ge=1, le=30, strict=True)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    model: str | None = Field(default=None, max_length=100)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: UUID
    options: studio_video.EditOptions


@router.get("/config")
async def config():
    encoders, muxers = await asyncio.to_thread(media_ffmpeg.inventory)
    return {
        **await video_runtime.status(),
        "enabled": settings.is_module_enabled("video_generation"),
        "editing_ready": "libx264" in encoders and "mp4" in muxers,
        "captions": await asyncio.to_thread(studio_video.captions.capabilities),
    }


@router.get("/assets")
async def assets(offset: int = 0):
    if not 0 <= offset <= 10000:
        raise HTTPException(422, "Invalid page")
    return await asyncio.to_thread(studio_video.history, offset)


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    try:
        return await studio_video.import_upload(file)
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        raise HTTPException(
            422,
            "Choose a supported video under 100 MiB, up to 30 minutes and 8192 pixels per side.",
        ) from exc
    finally:
        await file.close()


@router.post("/subtitles/import")
async def import_subtitles(file: UploadFile = File(...)):
    try:
        if not (file.filename or "").lower().endswith((".srt", ".vtt")):
            raise ValueError("Unsupported subtitle file")
        data = await file.read(studio_video.captions.MAX_IMPORT + 1)
        return {"cues": studio_video.captions.import_cues(data)}
    except (ValueError, OSError):
        raise HTTPException(
            422,
            "Choose valid UTF-8 or UTF-16 SRT/VTT subtitles under 1 MiB, with ordered cues within 30 minutes.",
        ) from None
    finally:
        await file.close()


@router.post("/generate", status_code=202)
async def generate(request: Generate):
    try:
        return await video_generation.submit(**request.model_dump())
    except video_generation.VideoUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(
            422,
            str(exc)
            if isinstance(exc, ValueError)
            else "Choose a valid starting image and leave room in the video queue.",
        ) from exc


@router.post("/continue", status_code=202)
async def continue_video(request: Continue):
    try:
        return await video_generation.submit_continuation(**request.model_dump())
    except video_generation.VideoUnavailable as exc:
        raise HTTPException(409, str(exc)) from None
    except (OSError, ValueError, KeyError):
        raise HTTPException(
            422,
            "Choose an available video with at least 17 frames and leave room in the queue. Extended videos must fit within 30 seconds.",
        ) from None


@router.post("/edit", status_code=202)
async def edit(request: Edit):
    try:
        info = await asyncio.to_thread(studio_video.detail, request.source_id)
        if request.options.captions:
            await asyncio.to_thread(
                studio_video.captions.transform,
                request.options.captions,
                info["duration"],
                request.options.start,
                request.options.end,
                request.options.speed,
            )
            if not await asyncio.to_thread(
                studio_video.captions.executable, request.options.captions.mode
            ):
                raise ValueError("Caption export is unavailable")
        return video_jobs.create("edit", request.model_dump(mode="json"))
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(422, "Choose an available video and leave room in the queue.") from exc


@router.get("/jobs")
async def jobs():
    return {"items": await asyncio.to_thread(video_jobs.history)}


@router.post("/jobs/{ident}/cancel")
async def cancel(ident: UUID):
    try:
        return await video_jobs.cancel(ident)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(404, "This job is unavailable.") from exc


@router.post("/jobs/{ident}/retry", status_code=202)
async def retry_job(ident: UUID):
    try:
        return await video_jobs.retry(ident)
    except (OSError, ValueError, KeyError):
        raise HTTPException(
            409, "This job cannot be resumed. Check its saved inputs and available queue space."
        ) from None


@router.get("/assets/{ident}")
async def detail(ident: UUID):
    try:
        return await asyncio.to_thread(studio_video.detail, ident)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(404, "This video is unavailable.") from exc


@router.get("/assets/{ident}/media")
async def media(ident: UUID, download: bool = False):
    record = await detail(ident)
    extension = {
        "video/mp4": "mp4",
        "video/webm": "webm",
        "video/quicktime": "mov",
        "video/x-matroska": "mkv",
    }.get(record["media_type"], "bin")
    return FileResponse(
        studio_video.file(ident),
        media_type=record["media_type"],
        filename=f"studio-video.{extension}",
        content_disposition_type="attachment" if download else "inline",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/assets/{ident}/thumbnail")
async def thumbnail(ident: UUID):
    await detail(ident)
    return FileResponse(
        studio_video.file(ident, "poster.jpg"),
        media_type="image/jpeg",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/assets/{ident}/clean-up")
async def clean_up_preview(
    ident: UUID,
    time: float = 0,
    denoise: studio_video.Strength = "off",
    sharpen: studio_video.Strength = "off",
):
    try:
        data = await studio_video.clean_up_preview(ident, time, denoise, sharpen)
        return Response(
            data, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"}
        )
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        raise HTTPException(422, "Choose a frame inside an available video.") from exc


@router.get("/assets/{ident}/frame")
async def frame(ident: UUID, time: float = 0, format: Literal["png", "jpeg"] = "png"):
    try:
        data = await studio_video.extract_frame(ident, time, format)
        return Response(
            data,
            media_type="image/" + format,
            headers={
                "Content-Disposition": f'attachment; filename="frame.{format}"',
                "X-Content-Type-Options": "nosniff",
            },
        )
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        raise HTTPException(422, "Choose a frame inside an available video.") from exc


@router.delete("/assets/{ident}", status_code=204)
async def delete(ident: UUID):
    if any(
        row["state"] in video_jobs.PENDING and row["parameters"].get("source_id") == str(ident)
        for row in video_jobs.history()
    ):
        raise HTTPException(409, "Wait for this video's export to finish before deleting it.")
    await detail(ident)
    await asyncio.to_thread(studio_video.delete, ident)

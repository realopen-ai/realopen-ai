"""Audio enhancement and original playback in Studio."""

import asyncio
import logging
import wave
from contextlib import suppress
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app.api.converter import UploadLimitRoute
from app.services.media import audio_enhancement, studio_audio

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/studio/audio-enhance", tags=["studio"], route_class=UploadLimitRoute)


@router.post("/upload")
async def enhance(
    request: Request,
    file: UploadFile | None = File(None),
    clip_id: UUID | None = Form(None),
    noise: Literal["off", "light", "medium", "strong"] = Form("medium"),
    normalize: bool = Form(True),
    pauses: Literal["off", "natural", "tight"] = Form("off"),
):
    if (file is None) == (clip_id is None):
        raise HTTPException(422, "Choose one audio file or saved clip.")
    if noise == "off" and not normalize and pauses == "off":
        raise HTTPException(422, "Choose at least one enhancement.")
    task = asyncio.create_task(
        audio_enhancement.enhance(
            file=file, clip_id=clip_id, noise=noise, normalize=normalize, pauses=pauses
        )
    )
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Enhancement cancelled.")
            await asyncio.wait({task}, timeout=0.2)
        return await task
    except (ValueError, FileNotFoundError, EOFError, wave.Error) as exc:
        raise HTTPException(
            422,
            "Choose a readable audio file under 100 MiB and 30 minutes, or an available saved clip.",
        ) from exc
    except (OSError, RuntimeError, TimeoutError, KeyError) as exc:
        logger.warning("Studio audio enhancement failed", exc_info=exc)
        raise HTTPException(
            503, "Audio enhancement could not finish. Check the FFmpeg installation and retry."
        ) from exc
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if file is not None:
            await file.close()


@router.get("/{ident}/original")
def original(ident: UUID):
    try:
        record = studio_audio.detail(ident)
        path = studio_audio.folder(ident) / "original.wav"
        if not record.get("original_url") or path.is_symlink() or not path.is_file():
            raise ValueError("Original unavailable")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(404, "The original audio is unavailable.") from exc
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})

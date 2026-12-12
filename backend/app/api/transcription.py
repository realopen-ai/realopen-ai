"""Studio file transcription, editable text and safe transcript downloads."""

import asyncio
import json
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response, FileResponse
from filelock import Timeout
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.api.voice import get_voice_status
from app.services.media import studio_transcription as service, ffmpeg as media_ffmpeg

router = APIRouter(prefix="/studio/transcripts", tags=["studio-transcription"])


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subtitles: bool = False
    audio_id: UUID | None = None
    video_id: UUID | None = None

    @model_validator(mode="after")
    def one_source(self):
        if (self.audio_id is None) == (self.video_id is None):
            raise ValueError("Choose exactly one source")
        return self


class Cue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=64)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=service.MAX_TEXT)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, max_length=service.MAX_TEXT)
    cues: list[Cue] | None = Field(default=None, max_length=service.subtitle_service.MAX_CUES)

    @model_validator(mode="after")
    def one_edit(self):
        if (self.text is None) == (self.cues is None):
            raise ValueError("Choose text or subtitle edits")
        return self


@router.get("/config")
async def config():
    status = await get_voice_status()
    encoders, _ = await asyncio.to_thread(media_ffmpeg.inventory)
    asr = status.get("asr") or {}
    # Native hosts expose lazy model metadata; local readiness has explicit validity.
    asr_ready = asr.get("valid") is True if "valid" in asr else bool(status.get("ready") and asr)
    return {
        "ready": bool(status.get("enabled") and asr_ready and "pcm_s16le" in encoders),
        "enabled": bool(status.get("enabled")),
        "asr": asr,
        "ffmpeg": "pcm_s16le" in encoders,
    }


@router.get("")
async def history():
    return {"items": await asyncio.to_thread(service.history)}


@router.post("", status_code=202)
async def create(source: Source):
    try:
        return await service.create(**source.model_dump())
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(
            422,
            "Choose an available clip with audio, up to 30 minutes, and enable speech recognition.",
        ) from None


@router.post("/upload", status_code=202)
async def upload(file: UploadFile = File(...), subtitles: bool = False):
    try:
        return await service.create(upload=file, subtitles=subtitles)
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(
            422,
            "Choose an audio or video file with sound under 100 MiB and 30 minutes, and enable speech recognition.",
        ) from None
    finally:
        await file.close()


@router.get("/{ident}")
async def detail(ident: UUID):
    try:
        return service.public(await asyncio.to_thread(service.read, ident))
    except (OSError, ValueError, KeyError):
        raise HTTPException(404, "Transcript unavailable.") from None


@router.post("/{ident}/cancel")
async def cancel(ident: UUID):
    try:
        return service.cancel(ident)
    except (OSError, ValueError, KeyError):
        raise HTTPException(404, "Transcript unavailable.") from None


@router.put("/{ident}")
async def edit(ident: UUID, value: Edit):
    try:
        return service.update(
            ident,
            value.text,
            cues=[cue.model_dump() for cue in value.cues] if value.cues is not None else None,
        )
    except (OSError, ValueError, KeyError, Timeout):
        raise HTTPException(
            409, "Wait for this transcript to finish before saving changes."
        ) from None


@router.delete("/{ident}")
async def delete(ident: UUID):
    try:
        service.delete(ident)
        return {"deleted": True}
    except (OSError, ValueError, KeyError, Timeout):
        raise HTTPException(409, "This transcript is active or unavailable.") from None


@router.get("/{ident}/export")
async def export(ident: UUID, format: Literal["txt", "json", "srt", "vtt"] = "txt"):
    record = await detail(ident)
    if record["state"] != "completed":
        raise HTTPException(409, "Wait for transcription to finish before exporting.")
    # Edited text no longer corresponds to the original approximate chunk boundaries.
    value = {
        key: record[key]
        for key in ("id", "name", "created_at", "duration", "model", "text", "edited")
    }
    if format in {"srt", "vtt"}:
        try:
            content = service.subtitle_service.export(
                record.get("cues", []), record["duration"], format
            )
        except ValueError:
            raise HTTPException(409, "Generate and save subtitle cues before exporting.") from None
    else:
        if record.get("subtitles"):
            value.update(cues=record.get("cues", []), subtitle_timing=record.get("subtitle_timing"))
        content = (
            record["text"] if format == "txt" else json.dumps(value, ensure_ascii=False, indent=2)
        )
    return Response(
        content,
        media_type="application/json"
        if format == "json"
        else "text/vtt"
        if format == "vtt"
        else "text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="transcript.{format}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{ident}/preview")
async def preview(ident: UUID):
    try:
        record = await asyncio.to_thread(service.read, ident)
        if record["state"] != "completed" or not record.get("preview"):
            raise ValueError("Preview unavailable")
        video = record["preview"]["kind"] == "video"
        path = service.folder(ident) / ("source" if video else "preview.wav")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Preview unavailable")
        mime = record["preview"]["media_type"]
        if mime not in {"audio/wav", "video/mp4", "video/webm", "video/quicktime"}:
            raise ValueError("Invalid preview")
        return FileResponse(
            path,
            media_type=mime,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )
    except (OSError, ValueError, KeyError):
        raise HTTPException(404, "Transcript preview unavailable.") from None

"""Voice chat REST endpoints — runtime readiness for the frontend mic button.

The frontend voiceStore (frontend/src/voice/voiceStore.ts) calls
``GET /api/voice/status`` as its CANONICAL readiness probe and parses the
response defensively:

    { "ready": bool, "enabled": bool, "asr": bool|obj, "tts": bool|obj,
      "missing": string[] }

where the per-side objects carry ``installed`` / ``valid`` booleans. The
full per-side dicts from ``app.voice.models_store`` are returned (the
tooltip can be precise); ``missing`` holds human-readable entries
("ASR: <model> (<reason>)", "TTS: …", "Runtime: <display>") mirroring the
shape the setup-wizard fallback path produces.

``ready`` is the FULL gate: both models installed AND valid for the
current profiles.yml selection, the runtime pip packages importable, and
VOICE_ENABLED on — exactly the conditions the /ws/voice ``start``
handshake enforces (app/voice/session.py), so the mic button never arms a
session that would immediately be rejected.

The heavier install-time view (download plan, sizes, wizard rows) stays in
GET /api/setup/status → ``voice`` summary (app/services/voice_model_installer).
"""

import logging
import asyncio
import io
import wave
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Literal
from uuid import UUID
from contextlib import suppress

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import httpx

from app.config import settings
from app.voice import models_store
from app.services.download_names import attachment
from app.services.inference import model_prefs
from app.services.voice import settings as voice_settings

logger = logging.getLogger(__name__)

router = APIRouter()

DICTATION_TIMEOUT_S = 300


class ReadAloudRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    voice: str | None = Field(default=None, min_length=1, max_length=160)


class ReadingRequest(BaseModel):
    text: str = Field(min_length=1, max_length=400000)


@router.post("/voice/speech/parts")
def reading_parts(request: ReadingRequest):
    """Prepare an answer for reading: no Markdown, in parts of a few sentences."""
    from app.voice.tts.chunker import split_for_reading

    return {"parts": split_for_reading(request.text)}


@router.post("/voice/speech")
async def read_aloud(request: ReadAloudRequest):
    """Render message audio with the voice-call provider and saved voice."""
    from app.voice.tts import create_tts_engine, TtsError

    if not settings.VOICE_ENABLED:
        raise HTTPException(503, "Voice is disabled")
    if not request.text.strip():
        raise HTTPException(400, "Speech text is empty")
    selected = voice_settings.get()
    spec = settings.get_voice_config().tts
    if request.voice is not None:
        choices = await get_voices()
        allowed = choices["builtin"] + [item["voice"] for item in choices["custom"]]
        if request.voice not in allowed:
            raise HTTPException(422, "Choose an available voice.")
    engine = None
    try:
        engine = create_tts_engine(
            SimpleNamespace(
                provider=spec.provider,
                model=spec.model,
                voice=request.voice or selected["voice"],
                voice_override=request.voice,
            )
        )
        pcm = bytearray()
        async with asyncio.timeout(120):
            async for chunk in engine.synthesize(request.text):
                if len(pcm) + len(chunk) > 32 * 1024 * 1024:
                    raise ValueError("Speech audio limit exceeded")
                pcm.extend(chunk)
        if not pcm or len(pcm) % 2:
            raise ValueError("Invalid speech audio")
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(settings.VOICE_TTS_SAMPLE_RATE)
            wav.writeframes(pcm)
        return Response(
            audio.getvalue(),
            media_type="audio/wav",
            headers={
                "X-Playback-Speed": str(selected["speed"]),
                "Cache-Control": "no-store",
            },
        )
    except TtsError as exc:
        logger.exception("Read aloud synthesis failed")
        message = (
            "This voice could not be prepared. Check your connection and Hugging Face access, then retry preparation."
            if exc.code == "tts_voice_preparation_failed"
            else "Speech unavailable"
        )
        raise HTTPException(502, message) from exc
    except Exception as exc:
        logger.exception("Read aloud synthesis failed")
        raise HTTPException(502, "Speech unavailable") from exc
    finally:
        if engine is not None:
            await engine.cancel()


@router.post("/voice/transcribe")
async def transcribe_dictation(request: Request, language: Optional[str] = None):
    """One-shot dictation using the same configured ASR as voice calls.

    Input is mono signed 16-bit little-endian PCM at 16 kHz, max 5 minutes.
    No agent loop or TTS is invoked.
    """
    from app.voice.asr import AsrError, create_asr_engine
    from app.voice.asr.languages import spoken_language

    if not settings.VOICE_ENABLED:
        raise HTTPException(503, "Voice is disabled")
    pcm = bytearray()
    async for chunk in request.stream():
        if len(pcm) + len(chunk) > 16000 * 2 * 300:
            raise HTTPException(413, "Dictation exceeds 5 minutes")
        pcm.extend(chunk)
    if not pcm or len(pcm) % 2:
        raise HTTPException(400, "Expected nonempty 16 kHz signed 16-bit PCM")
    spec = settings.get_voice_config().asr
    # Minutes of speech, and perhaps loading the model first, need longer than a
    # sentence in a voice call.
    if spec:
        spec = SimpleNamespace(
            **{**vars(spec), "language": spoken_language(language, spec.language)},
            inference_timeout=DICTATION_TIMEOUT_S,
        )
    engine = create_asr_engine(spec)
    try:
        await engine.start_stream()
        await engine.feed_audio(bytes(pcm))
        return {"text": await engine.finish_stream()}
    except AsrError as exc:
        raise HTTPException(502, exc.message) from exc
    finally:
        await engine.cancel()


class VoiceSettingsRequest(BaseModel):
    voice: Optional[str] = None
    speed: Optional[float] = None
    persona: Optional[str] = None
    custom_personas: Optional[List[Dict[str, Any]]] = None


@router.get("/voice/settings")
async def get_voice_settings():
    return {
        **voice_settings.get(),
        "personas": voice_settings.PERSONAS,
        "model": await model_prefs.task_row("voice"),
    }


@router.put("/voice/settings")
async def put_voice_settings(request: VoiceSettingsRequest):
    try:
        payload = request.model_dump(exclude_none=True)
        if "voice" in payload and settings.VOICE_RUNTIME_URL:
            async with httpx.AsyncClient(timeout=300.0) as client:
                response = await client.post(
                    settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices/prepare",
                    json={"voice": payload["voice"]},
                )
                if response.is_error:
                    detail = response.json().get("detail", response.text)
                    raise HTTPException(response.status_code, detail)
        return voice_settings.update(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        logger.exception("Voice preparation failed")
        raise HTTPException(502, "Could not prepare voice. Check server logs.") from exc


@router.get("/voice/voices")
async def get_voices():
    from app.services.voice.catalog import BUILTINS

    builtins = list(BUILTINS)
    custom = []
    if settings.VOICE_RUNTIME_URL:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                response = await client.get(settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices")
                response.raise_for_status()
                custom = response.json().get("custom", [])
        except Exception:
            pass
    return {"builtin": builtins, "custom": custom}


@router.post("/voice/voices")
async def upload_voice(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".wav"):
        raise HTTPException(400, "Voice sample must be a .wav file")
    data = await file.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "Voice sample is larger than 20 MB")
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            response = await client.post(
                settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices",
                content=data,
                headers={
                    "Content-Type": "audio/wav",
                    "X-Voice-Name": file.filename or "voice.wav",
                },
            )
            if response.is_error:
                detail = response.json().get("detail", response.text)
                raise HTTPException(response.status_code, detail)
            return response.json()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Voice import failed")
        raise HTTPException(502, "Could not import voice. Check server logs.") from exc


def _side_missing(label: str, side: dict) -> Optional[str]:
    """One human-readable missing entry for a side (None when ready)."""
    if side.get("valid"):
        return None
    model = side.get("model")
    reason = side.get("reason") or "not_ready"
    if model:
        return f"{label}: {model} ({reason})"
    return f"{label}: {reason}"


def _runtime_missing() -> List[str]:
    """Missing voice runtime pip packages (setup-side probe, guarded).

    Uses the installer's find_spec-based probe — cheap, no model loading.
    """
    try:
        from app.services.voice import model_installer as voice_model_installer

        return [
            f"Runtime: {entry.get('description') or entry.get('id')}"
            for entry in voice_model_installer.voice_runtime_entries()
        ]
    except Exception as e:  # noqa: BLE001 — optional integration
        logger.debug("voice runtime probe unavailable: %s", e)
        return []


@router.get("/voice/status")
async def get_voice_status():
    """Voice pipeline readiness (the mic button's gate)."""
    if settings.VOICE_RUNTIME_URL:
        url = settings.VOICE_RUNTIME_URL.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{url}/health")
                response.raise_for_status()
                native = response.json()
            return {
                "ready": bool(native.get("ready")) and settings.VOICE_ENABLED,
                "enabled": settings.VOICE_ENABLED,
                "asr": native.get("asr") or {"valid": True},
                "tts": native.get("tts") or {"valid": True},
                "missing": [],
                "runtime": "host-native",
            }
        except Exception as exc:
            logger.warning("Host voice runtime unavailable: %s", exc)
            return {
                "ready": False,
                "enabled": settings.VOICE_ENABLED,
                "asr": {"valid": False, "reason": "host_runtime_unavailable"},
                "tts": {"valid": False, "reason": "host_runtime_unavailable"},
                "missing": ["Host voice runtime unavailable. Check server logs."],
                "runtime": "host-native",
            }
    status = models_store.voice_dependency_status()
    asr = status["asr"]
    tts = status["tts"]
    missing = [entry for entry in (_side_missing("ASR", asr), _side_missing("TTS", tts)) if entry]
    runtime_missing = [
        f"Runtime: {entry.get('description') or entry.get('id')}"
        for entry in status.get("runtime", [])
    ]
    missing.extend(runtime_missing)
    ready = bool(status["ready"]) and not runtime_missing and status["enabled"]
    return {
        "ready": ready,
        "enabled": bool(status["enabled"]),
        "asr": asr,
        "tts": tts,
        "missing": missing,
    }


class StudioSpeechRequest(ReadAloudRequest):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/studio/audio")
async def generate_studio_audio(body: StudioSpeechRequest, request: Request):
    from app.services.media import studio_audio

    voice = body.voice or voice_settings.get()["voice"]
    task = asyncio.create_task(read_aloud(ReadAloudRequest(text=body.text, voice=voice)))
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Audio generation cancelled.")
            await asyncio.wait({task}, timeout=0.2)
        response = await task
        return await asyncio.to_thread(studio_audio.save, body.text.strip(), voice, response.body)
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@router.get("/studio/audio")
async def studio_audio_history(offset: int = Query(default=0, ge=0, le=100000)):
    from app.services.media import studio_audio

    return await asyncio.to_thread(studio_audio.history, offset)


@router.get("/studio/audio-formats")
async def studio_audio_formats():
    from app.services.media import audio_exports

    return await asyncio.to_thread(audio_exports.capabilities)


@router.get("/studio/audio/{ident}/export")
async def export_studio_audio(
    ident: UUID, request: Request, format: Literal["wav", "mp3", "flac"] = "wav"
):
    from app.services.media import audio_exports

    task = asyncio.create_task(audio_exports.export(ident, format))
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Audio export cancelled.")
            await asyncio.wait({task}, timeout=0.2)
        data, filename = await task
        return Response(
            data,
            media_type=audio_exports.FORMATS[format][0],
            headers={**attachment(filename), "Cache-Control": "no-store"},
        )
    except (FileNotFoundError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(404, "Audio clip is unavailable.") from exc
    except (OSError, RuntimeError, TimeoutError) as exc:
        logger.exception("Audio export failed")
        raise HTTPException(
            503,
            "Audio export could not finish. Refresh export options or run runtime setup "
            "to install FFmpeg.",
        ) from exc
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@router.get("/studio/audio/{ident}")
async def studio_audio_detail(ident: UUID):
    from app.services.media import studio_audio

    try:
        return await asyncio.to_thread(studio_audio.detail, ident)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(404, "Audio clip is unavailable.") from exc


@router.get("/studio/audio/{ident}/audio")
async def studio_audio_file(ident: UUID, download: bool = False):
    from app.services.media import studio_audio

    try:
        await asyncio.to_thread(studio_audio.detail, ident)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(404, "Audio clip is unavailable.") from exc
    # Browsers need byte ranges to seek reliably, including for the ±10s buttons.
    return FileResponse(
        studio_audio.folder(ident) / "audio.wav",
        media_type="audio/wav",
        filename=f"speech-{ident}.wav" if download else None,
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/studio/audio/{ident}", status_code=204)
async def delete_studio_audio(ident: UUID):
    from app.services.media import studio_audio

    try:
        await asyncio.to_thread(studio_audio.delete, ident)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(404, "Audio clip is unavailable.") from exc
    return Response(status_code=204)


class VoiceSelectionRequest(BaseModel):
    voice: str = Field(min_length=1, max_length=160)


class VoiceRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


async def _check_voice(name):
    choices = await get_voices()
    if name not in choices["builtin"] + [entry["voice"] for entry in choices["custom"]]:
        raise HTTPException(422, "Choose an available voice.")


@router.get("/voice/catalog")
async def voice_catalog():
    from app.services.voice import catalog as catalog

    if not settings.VOICE_RUNTIME_URL:
        return {
            "voices": await asyncio.to_thread(
                catalog.catalog, getattr(settings.get_voice_config().tts, "language", None)
            ),
            "management_available": False,
        }
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices")
            response.raise_for_status()
        native = response.json()
        voices = native.get("catalog")
        if not isinstance(voices, list):
            voices = [
                {
                    "id": name,
                    "voice": name,
                    "name": name.replace("_", " ").title(),
                    "custom": False,
                    "status": "unknown",
                }
                for name in catalog.BUILTINS
            ]
            voices += [
                {**entry, "custom": True, "status": "ready"} for entry in native.get("custom", [])
            ]
        return {"voices": voices, "management_available": native.get("management_version", 0) >= 1}
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            503,
            "Voice details are unavailable. Check that the native runtime is running, then retry.",
        ) from exc


@router.post("/voice/prepare")
async def prepare_voice(body: VoiceSelectionRequest):
    await _check_voice(body.voice)
    if not settings.VOICE_ENABLED:
        raise HTTPException(503, "Enable Voice before preparing a voice.")
    try:
        if settings.VOICE_RUNTIME_URL:
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(
                    settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices/prepare",
                    json={"voice": body.voice},
                )
                response.raise_for_status()
        else:
            from app.voice.tts import create_tts_engine
            from app.voice.hf_cache import online_hub

            spec = settings.get_voice_config().tts
            engine = create_tts_engine(
                SimpleNamespace(
                    provider=spec.provider,
                    model=spec.model,
                    language=spec.language,
                    voice=body.voice,
                )
            )
            model = await engine.warm_up()
            with online_hub():
                await asyncio.to_thread(model.get_state_for_audio_prompt, body.voice)
        return {"ready": True, "voice": body.voice}
    except Exception as exc:
        logger.exception("Voice preparation failed")
        raise HTTPException(
            502,
            "This voice could not be prepared. Check your connection and Hugging Face access, then retry.",
        ) from exc


@router.post("/voice/preview")
async def preview_voice(body: VoiceSelectionRequest, request: Request):
    task = asyncio.create_task(
        read_aloud(
            ReadAloudRequest(
                text="Hello! This is a short preview of my voice. How does it sound?",
                voice=body.voice,
            )
        )
    )
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Voice preview cancelled.")
            await asyncio.wait({task}, timeout=0.2)
        return await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


async def _manage_custom_voice(ident, method, payload=None):
    from app.services.voice.catalog import validate_custom_id

    try:
        validate_custom_id(ident)
    except ValueError as exc:
        raise HTTPException(422, "Invalid custom voice.") from exc
    if not settings.VOICE_RUNTIME_URL:
        raise HTTPException(503, "Custom voices require the native voice runtime.")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method, settings.VOICE_RUNTIME_URL.rstrip("/") + "/v1/voices/" + ident, json=payload
            )
            if response.status_code == 404:
                raise HTTPException(
                    404,
                    "Custom voice not found, or the native runtime needs a restart after updating.",
                )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        logger.exception("Custom voice update failed")
        raise HTTPException(502, "The custom voice could not be updated. Please retry.") from exc


@router.patch("/voice/voices/{ident}")
async def rename_custom_voice(ident: str, body: VoiceRenameRequest):
    if not body.name.strip():
        raise HTTPException(422, "Enter a voice name.")
    return await _manage_custom_voice(ident, "PATCH", {"name": body.name.strip()})


@router.delete("/voice/voices/{ident}")
async def delete_custom_voice(ident: str):
    selected = voice_settings.get()["voice"]
    replacing = selected == "custom:" + ident
    from app.services.voice.catalog import validate_custom_id

    try:
        validate_custom_id(ident)
    except ValueError as exc:
        raise HTTPException(422, "Invalid custom voice.") from exc
    if replacing:
        await prepare_voice(VoiceSelectionRequest(voice="mary"))
    result = await _manage_custom_voice(ident, "DELETE")
    # Do not overwrite a newer selection while the native request was in flight.
    if voice_settings.get()["voice"] == "custom:" + ident:
        voice_settings.update({"voice": "mary"})
    return result

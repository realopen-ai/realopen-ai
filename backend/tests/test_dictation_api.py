import httpx
import pytest
from fastapi import FastAPI

from app.api import voice
from app.config import settings
from app.voice import asr


@pytest.mark.asyncio
@pytest.mark.parametrize("pcm", [b"\x00\x01", b"\0" * 9600000])
async def test_dictation_uses_configured_asr(monkeypatch, pcm):
    received = []

    class Engine:
        async def start_stream(self):
            received.append("start")

        async def feed_audio(self, pcm):
            received.append(pcm)

        async def finish_stream(self):
            return "A dictated message"

        async def cancel(self):
            received.append("cancel")

    def create(spec):
        configured = settings.get_voice_config().asr
        assert (spec.provider, spec.model) == (configured.provider, configured.model)
        assert spec.inference_timeout == 300
        return Engine()

    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(asr, "create_asr_engine", create)
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/voice/transcribe", content=pcm)
    assert response.status_code == 200
    assert response.json() == {"text": "A dictated message"}
    assert received == ["start", pcm, "cancel"]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload,status", [(b"", 400), (b"x", 400), (b"\0" * (9600000 + 2), 413)])
async def test_dictation_rejects_invalid_audio(monkeypatch, payload, status):
    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(
        asr, "create_asr_engine", lambda spec: pytest.fail("Invalid audio must not load ASR")
    )
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/voice/transcribe", content=payload)
    assert response.status_code == status


@pytest.mark.asyncio
async def test_dictation_disabled(monkeypatch):
    monkeypatch.setattr(settings, "VOICE_ENABLED", False)
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/voice/transcribe", content=b"\0\0")
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_dictation_asr_error_cleans_up(monkeypatch):
    cleaned = []

    class Engine:
        async def start_stream(self):
            raise asr.AsrError("ASR runtime unavailable")

        async def cancel(self):
            cleaned.append(True)

    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(asr, "create_asr_engine", lambda spec: Engine())
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/voice/transcribe", content=b"\0\0")
    assert response.status_code == 502
    assert cleaned == [True]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query,expected",
    [("", "English"), ("?language=ar", "Arabic"), ("?language=auto", None), ("?language=xx", "English")],
)
async def test_dictation_in_the_language_of_the_user(monkeypatch, query, expected):
    heard = []

    class Engine:
        async def start_stream(self): ...
        async def feed_audio(self, pcm): ...
        async def finish_stream(self):
            return "text"

        async def cancel(self): ...

    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(
        asr, "create_asr_engine", lambda spec: heard.append(spec.language) or Engine()
    )
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(f"/api/voice/transcribe{query}", content=b"\0\0")
    assert response.status_code == 200
    assert heard == [expected]

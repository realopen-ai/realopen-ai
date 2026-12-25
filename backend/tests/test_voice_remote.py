from types import SimpleNamespace

import httpx
import pytest

from app.config import settings
from app.voice.asr import create_asr_engine
from app.voice.remote import RemoteAsrEngine, RemoteTtsEngine
from app.voice.tts import create_tts_engine

_HTTPX_ASYNC_CLIENT = httpx.AsyncClient


def _client_factory(transport):
    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _HTTPX_ASYNC_CLIENT(*args, **kwargs)

    return factory


@pytest.mark.asyncio
async def test_remote_asr_buffers_once_and_forces_profile_language(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        seen["language"] = request.url.params["language"]
        return httpx.Response(200, json={"text": "new project ideas"})

    monkeypatch.setattr(
        "app.voice.remote.httpx.AsyncClient",
        _client_factory(httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", "http://voice:8766/")
    engine = RemoteAsrEngine(SimpleNamespace(language="English"))
    await engine.start_stream()
    await engine.feed_audio(b"one")
    await engine.feed_audio(b"two")
    assert await engine.get_partial() == ""
    assert await engine.finish_stream() == "new project ideas"
    assert seen == {"body": b"onetwo", "language": "English"}
    for chosen, sent in (("French", "French"), (None, "")):
        engine.set_language(chosen)
        await engine.start_stream()
        await engine.feed_audio(b"one")
        await engine.finish_stream()
        assert seen["language"] == sent


@pytest.mark.asyncio
async def test_remote_tts_streams_pcm(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tts"
        return httpx.Response(200, content=b"pcm-audio")

    monkeypatch.setattr(
        "app.voice.remote.httpx.AsyncClient",
        _client_factory(httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", "http://voice:8766")
    engine = RemoteTtsEngine(SimpleNamespace())
    assert b"".join([chunk async for chunk in engine.synthesize("hello")]) == b"pcm-audio"


def test_factories_use_host_runtime_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", "http://voice:8766")
    asr = create_asr_engine(SimpleNamespace(provider="qwen3-asr"))
    tts = create_tts_engine(SimpleNamespace(provider="pocket-tts"))
    assert isinstance(asr, RemoteAsrEngine)
    assert isinstance(tts, RemoteTtsEngine)


@pytest.mark.asyncio
async def test_explicit_speech_voice_does_not_use_saved_chat_voice(monkeypatch):
    import json
    from app.services.voice import settings as voice_settings

    payloads = []

    def handler(request):
        if request.url.path == "/v1/voices/prepare":
            assert json.loads(request.content) == {"voice": "anna"}
            return httpx.Response(200, json={"ready": True})
        payloads.append(json.loads(request.content))
        return httpx.Response(200, content=b"pcm")

    monkeypatch.setattr(
        "app.voice.remote.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", "http://voice:8766")
    saved = {"voice": "custom:my-voice"}
    monkeypatch.setattr(voice_settings, "get", lambda: saved)
    studio = RemoteTtsEngine(SimpleNamespace(voice="anna", voice_override="anna"))
    chat = RemoteTtsEngine(SimpleNamespace(voice="mary"))
    for engine in (studio, chat):
        assert b"".join([chunk async for chunk in engine.synthesize("Hello")]) == b"pcm"
    saved["voice"] = "alba"
    for engine in (studio, chat):
        _ = [chunk async for chunk in engine.synthesize("Again")]
    assert [value["voice"] for value in payloads] == ["anna", "custom:my-voice", "anna", "alba"]


def test_studio_voice_reaches_native_runtime_and_saved_clip(monkeypatch, tmp_path):
    import json
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import voice
    from app.services.media import studio_audio
    from app.services.voice import settings as voice_settings

    payloads = []

    def handler(request):
        if request.url.path == "/v1/voices/prepare":
            assert json.loads(request.content) == {"voice": "anna"}
            return httpx.Response(200, json={"ready": True})
        assert request.url.path == "/v1/tts"
        payloads.append(json.loads(request.content))
        return httpx.Response(200, content=b"\x00\x00" * 2400)

    monkeypatch.setattr(
        "app.voice.remote.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", "http://voice:8766")
    monkeypatch.setattr(settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(voice_settings, "get", lambda: {"voice": "custom:my-voice", "speed": 1.0})
    monkeypatch.setattr(
        voice, "get_voices", AsyncMock(return_value={"builtin": ["anna"], "custom": []})
    )
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "clips")
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    response = TestClient(app).post("/api/studio/audio", json={"text": "Hello", "voice": "anna"})
    assert response.status_code == 200
    assert response.json()["voice"] == "anna"
    assert payloads == [{"text": "Hello", "voice": "anna"}]
    assert voice_settings.get()["voice"] == "custom:my-voice"

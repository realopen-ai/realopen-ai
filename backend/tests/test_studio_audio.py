"""Studio saves actual WAV clips without changing global voice preferences."""

import asyncio
import io
import json
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import voice
from app.services.media import studio_audio
from app.voice import tts


@pytest.fixture
def audio_api(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "audio")
    monkeypatch.setattr(voice.settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(voice.voice_settings, "get", lambda: {"voice": "mary", "speed": 1.5})
    monkeypatch.setattr(
        voice, "get_voices", AsyncMock(return_value={"builtin": ["mary", "alba"], "custom": []})
    )
    engine = SimpleNamespace(cancel=AsyncMock())

    async def synthesize(text):
        yield b"\x00\x00" * 24000

    engine.synthesize = synthesize
    captured = []

    def create(spec):
        captured.append(spec)
        return engine

    monkeypatch.setattr(tts, "create_tts_engine", create)
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    return TestClient(app), engine, captured


def test_generate_persists_voice_script_wav_and_can_delete(audio_api):
    client, engine, captured = audio_api
    response = client.post("/api/studio/audio", json={"text": "Hello Studio", "voice": "alba"})
    assert response.status_code == 200
    clip = response.json()
    assert clip["text"] == "Hello Studio"
    assert clip["voice"] == captured[0].voice == "alba"
    assert voice.voice_settings.get()["voice"] == "mary"
    assert clip["duration"] > 0
    assert client.get("/api/studio/audio").json()["items"] == [clip]
    assert client.get(f"/api/studio/audio/{clip['id']}").json() == clip
    wav = client.get(clip["audio_url"] + "?download=true")
    assert wav.headers["content-type"] == "audio/wav"
    assert "attachment" in wav.headers["content-disposition"]
    with wave.open(io.BytesIO(wav.content)) as decoded:
        assert decoded.getnframes() == 24000
    assert client.delete(f"/api/studio/audio/{clip['id']}").status_code == 204
    assert client.get(clip["audio_url"]).status_code == 404
    assert client.get("/api/studio/audio").json()["items"] == []
    engine.cancel.assert_awaited_once()


def test_rejects_bad_voice_text_disabled_and_unsafe_paths(audio_api):
    client, _, _ = audio_api
    for payload in ({"text": "x" * 4001}, {"text": "Hello", "voice": "../../secret"}):
        assert client.post("/api/studio/audio", json=payload).status_code == 422
    assert client.post("/api/studio/audio", json={"text": " "}).status_code == 400
    assert client.get("/api/studio/audio/not-a-uuid/audio").status_code == 422
    assert client.get("/api/studio/audio?offset=-1").status_code == 422
    voice.settings.VOICE_ENABLED = False
    assert client.post("/api/studio/audio", json={"text": "Hello"}).status_code == 503
    assert not studio_audio.root().exists()


def test_failed_synthesis_is_not_published_or_exposed(audio_api):
    client, engine, _ = audio_api

    async def failed(text):
        raise RuntimeError("private/path/token")
        yield b""

    engine.synthesize = failed
    response = client.post("/api/studio/audio", json={"text": "Hello"})
    assert response.status_code == 502
    assert "private/path" not in response.text
    assert client.get("/api/studio/audio").json()["items"] == []


@pytest.mark.asyncio
async def test_disconnect_cancels_synthesis_without_publishing(audio_api):
    _, engine, _ = audio_api

    async def slow(text):
        await asyncio.sleep(30)
        yield b"\x00\x00"

    engine.synthesize = slow
    request = SimpleNamespace(is_disconnected=AsyncMock(side_effect=[False, True]))
    with pytest.raises(HTTPException) as error:
        await voice.generate_studio_audio(voice.StudioSpeechRequest(text="Hello"), request)
    assert error.value.status_code == 499
    engine.cancel.assert_awaited_once()
    assert not studio_audio.root().exists()


def test_bad_audio_leaves_no_partial_clip_and_history_skips_staging(audio_api):
    with pytest.raises((wave.Error, EOFError)):
        studio_audio.save("Hello", "mary", b"not a wav")
    assert not studio_audio.root().exists()
    studio_audio.root().mkdir()
    (studio_audio.root() / ".audio-staging").mkdir()
    assert studio_audio.history()["items"] == []


def test_clip_paths_do_not_follow_directory_symlinks(audio_api, tmp_path):
    ident = "00000000-0000-0000-0000-000000000001"
    studio_audio.root().mkdir()
    external = tmp_path / "external"
    external.mkdir()
    (external / "clip.json").write_text(json.dumps({"private": True}))
    (studio_audio.root() / ident).symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError):
        studio_audio.detail(ident)
    assert studio_audio.history()["items"] == []


def test_history_paginates_and_ignores_corrupt_or_incomplete_clips(audio_api):
    client, _, _ = audio_api
    first = client.post("/api/studio/audio", json={"text": "Hello"}).json()
    audio = studio_audio.read(first["id"])
    for number in range(31):
        studio_audio.save(f"Script {number}", "mary", audio)
    page = studio_audio.history()
    assert len(page["items"]) == 30 and page["more"]
    second = studio_audio.history(30)
    assert len(second["items"]) == 2 and not second["more"]
    assert not {clip["id"] for clip in page["items"]} & {clip["id"] for clip in second["items"]}
    target = studio_audio.folder(first["id"])
    (target / "clip.json").write_text('{"broken": true}')
    assert client.get(f"/api/studio/audio/{first['id']}").status_code == 404
    assert len(studio_audio.history(30)["items"]) == 1


def test_audio_supports_browser_byte_ranges_for_seeking(audio_api):
    client, _, _ = audio_api
    clip = client.post("/api/studio/audio", json={"text": "Hello"}).json()
    full = client.get(clip["audio_url"])
    assert full.headers["accept-ranges"] == "bytes"
    partial = client.get(clip["audio_url"], headers={"Range": "bytes=44-243"})
    assert partial.status_code == 206
    assert partial.headers["content-range"] == f"bytes 44-243/{len(full.content)}"
    assert partial.content == full.content[44:244]
    suffix = client.get(clip["audio_url"], headers={"Range": "bytes=-100"})
    assert suffix.status_code == 206
    assert suffix.content == full.content[-100:]
    assert client.get(clip["audio_url"], headers={"Range": "bytes=99999999-"}).status_code == 416

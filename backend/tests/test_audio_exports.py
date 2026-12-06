"""Exports preserve originals, constrain commands, and clean up failed conversions."""

import asyncio
import io
import shutil
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import voice
from app.services.media import audio_exports, studio_audio


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "clips")
    wav = io.BytesIO()
    with wave.open(wav, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(24000)
        out.writeframes(b"\0\0" * 2400)
    return studio_audio.save('Hello / world!\r\n"title"', "anna", wav.getvalue())


@pytest.fixture
def api(saved):
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    return TestClient(app)


def test_wav_export_is_original_and_works_without_ffmpeg(saved, api, monkeypatch):
    monkeypatch.setattr(audio_exports.shutil, "which", lambda _: None)
    formats = api.get("/api/studio/audio-formats").json()
    assert formats == {
        "ffmpeg_available": False,
        "formats": [
            {"id": "wav", "available": True},
            {"id": "mp3", "available": False},
            {"id": "flac", "available": False},
        ],
    }
    response = api.get(f"/api/studio/audio/{saved['id']}/export?format=wav")
    assert response.status_code == 200
    assert response.content == studio_audio.read(saved["id"])
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["cache-control"] == "no-store"
    assert (
        f'filename="hello-world-title-{saved["id"][:8]}.wav"'
        in response.headers["content-disposition"]
    )
    assert api.get(f"/api/studio/audio/{saved['id']}/export?format=mp3").status_code == 503
    assert api.get(f"/api/studio/audio/{saved['id']}/export?format=../../secret").status_code == 422
    assert api.get("/api/studio/audio/not-a-uuid/export").status_code == 422
    assert (
        api.get("/api/studio/audio/00000000-0000-0000-0000-000000000000/export").status_code == 404
    )


def test_capabilities_detect_encoders_and_refresh_after_install(tmp_path, monkeypatch):
    executable = tmp_path / "ffmpeg"
    executable.touch()
    audio_exports._encoders.cache_clear()
    monkeypatch.setattr(audio_exports.shutil, "which", lambda _: None)
    assert not audio_exports.capabilities()["ffmpeg_available"]
    monkeypatch.setattr(audio_exports.shutil, "which", lambda _: str(executable))
    monkeypatch.setattr(
        audio_exports.subprocess,
        "run",
        lambda args, **kw: SimpleNamespace(
            stdout=" E mp3\n E flac"
            if "-muxers" in args
            else " A....D libmp3lame MP3\n A....D flac FLAC\n V....D fake VIDEO"
        ),
    )
    assert all(item["available"] for item in audio_exports.capabilities()["formats"])
    audio_exports._encoders.cache_clear()
    monkeypatch.setattr(
        audio_exports.subprocess,
        "run",
        lambda args, **kw: SimpleNamespace(
            stdout=" E flac" if "-muxers" in args else " A....D flac FLAC"
        ),
    )
    formats = {item["id"]: item["available"] for item in audio_exports.capabilities()["formats"]}
    assert formats == {"wav": True, "mp3": False, "flac": True}
    audio_exports._encoders.cache_clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("format", ["mp3", "flac"])
async def test_conversion_uses_fixed_arguments_and_removes_temporary_files(
    saved, monkeypatch, format
):
    original = studio_audio.read(saved["id"])
    monkeypatch.setattr(
        audio_exports, "capabilities", lambda: {"formats": [{"id": format, "available": True}]}
    )
    monkeypatch.setattr(audio_exports.shutil, "which", lambda _: "/trusted/ffmpeg")
    outputs = []

    async def start(*args, **kwargs):
        assert args[0] == "/trusted/ffmpeg"
        assert "-nostdin" in args
        assert args[args.index("-f") + 1] == format
        assert args[args.index("-i") + 1] == str(studio_audio.folder(saved["id"]) / "audio.wav")
        assert args[args.index("-c:a") + 1] == audio_exports.FORMATS[format][1]
        output = Path(args[-1])
        outputs.append(output)
        output.write_bytes(b"converted-audio")
        return SimpleNamespace(returncode=0, wait=AsyncMock(return_value=0))

    monkeypatch.setattr(audio_exports.asyncio, "create_subprocess_exec", start)
    data, name = await audio_exports.export(saved["id"], format)
    assert data == b"converted-audio" and name.endswith("." + format)
    assert not outputs[0].parent.exists()
    assert studio_audio.read(saved["id"]) == original


@pytest.mark.asyncio
async def test_cancelled_export_kills_process_and_cleans_temporary_directory(saved, monkeypatch):
    monkeypatch.setattr(
        audio_exports, "capabilities", lambda: {"formats": [{"id": "mp3", "available": True}]}
    )
    monkeypatch.setattr(audio_exports.shutil, "which", lambda _: "/trusted/ffmpeg")
    started = asyncio.Event()
    stopped = asyncio.Event()
    output = []
    process = SimpleNamespace(returncode=None)

    async def wait():
        await stopped.wait()

    def kill():
        process.returncode = -9
        stopped.set()

    async def start(*args, **kwargs):
        output.append(Path(args[-1]))
        process.wait, process.kill = wait, kill
        started.set()
        return process

    monkeypatch.setattr(audio_exports.asyncio, "create_subprocess_exec", start)
    task = asyncio.create_task(audio_exports.export(saved["id"], "mp3"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()
    assert not output[0].parent.exists()


@pytest.mark.asyncio
async def test_failed_conversion_is_sanitized_by_api(saved, api, monkeypatch):
    monkeypatch.setattr(
        audio_exports, "export", AsyncMock(side_effect=RuntimeError("private/path/token"))
    )
    response = api.get(f"/api/studio/audio/{saved['id']}/export?format=mp3")
    assert response.status_code == 503
    assert "private/path" not in response.text


@pytest.mark.asyncio
@pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="FFmpeg is not installed in this environment"
)
@pytest.mark.parametrize("format", ["mp3", "flac"])
async def test_real_ffmpeg_roundtrip(saved, format):
    if not any(
        item["id"] == format and item["available"]
        for item in audio_exports.capabilities()["formats"]
    ):
        pytest.skip("This FFmpeg build lacks the required encoder")
    data, _ = await audio_exports.export(saved["id"], format)
    result = subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-i", "pipe:0", "-f", "wav", "pipe:1"],
        input=data,
        capture_output=True,
        check=True,
        timeout=10,
    )
    with wave.open(io.BytesIO(result.stdout)) as decoded:
        assert decoded.getframerate() == 24000
        assert decoded.getnframes() > 0

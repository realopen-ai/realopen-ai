import io
import math
import shutil
import struct
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import audio_enhancement, voice
from app.services.media import converter, studio_audio


def make_wav(pcm):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    return data.getvalue()


def sample_wav(amplitude):
    rate = 48000
    second = b"".join(
        struct.pack("<h", round(amplitude * math.sin(2 * math.pi * 440 * index / rate)))
        for index in range(rate)
    )
    return make_wav(second * 2)


@pytest.fixture
def client(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are required")
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "audio")
    monkeypatch.setattr(converter, "root", lambda: tmp_path / "converter")
    app = FastAPI()
    app.include_router(audio_enhancement.router, prefix="/api")
    app.include_router(voice.router, prefix="/api")
    with TestClient(app) as client:
        yield client


def test_enhancement_saves_both_versions_and_preserves_timing(client):
    source = sample_wav(1200)
    response = client.post(
        "/api/studio/audio-enhance/upload",
        files={"file": ("recording.wav", source, "audio/wav")},
        data={"noise": "medium", "normalize": "true"},
    )
    assert response.status_code == 200, response.text
    clip = response.json()
    assert clip["normalized"] is True
    assert clip["duration"] == 2
    assert client.get("/api/studio/audio").json()["items"] == [clip]

    original = client.get(clip["original_url"])
    enhanced = client.get(clip["audio_url"])
    for audio in [original, enhanced]:
        assert audio.status_code == 200
        assert audio.headers["content-type"] == "audio/wav"
        with wave.open(io.BytesIO(audio.content)) as wav:
            assert wav.getnframes() == 96000
            assert wav.getframerate() == 48000
            assert wav.getnchannels() == 1
            pcm = wav.readframes(96000)
            if audio is enhanced:
                assert max(samples[0] for samples in struct.iter_unpack("<h", pcm)) > 1200
            else:
                with wave.open(io.BytesIO(source)) as wav_source:
                    assert pcm == wav_source.readframes(96000)
    assert client.get(clip["original_url"], headers={"Range": "bytes=0-63"}).status_code == 206
    assert not list(converter.root().iterdir())
    assert client.delete(f"/api/studio/audio/{clip['id']}").status_code == 204
    assert client.get(clip["original_url"]).status_code == 404


def test_silent_library_clip_can_be_enhanced_without_loudness_measurement(client):
    source = sample_wav(0)
    saved = studio_audio.save("Silent clip", "mary", source)
    response = client.post(
        "/api/studio/audio-enhance/upload",
        data={"clip_id": saved["id"], "noise": "off", "normalize": "true"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["normalized"] is False
    assert studio_audio.read(saved["id"]) == source
    assert client.get(saved["audio_url"]).status_code == 200


def test_noise_reduction_keeps_a_transient_at_the_same_position(client):
    source = make_wav(b"\0\0" * 47500 + struct.pack("<h", 22000) + b"\0\0" * 499)
    response = client.post(
        "/api/studio/audio-enhance/upload",
        files={"file": ("transient.wav", source, "audio/wav")},
        data={"noise": "strong", "normalize": "false"},
    )
    assert response.status_code == 200, response.text
    audio = client.get(response.json()["audio_url"])
    with wave.open(io.BytesIO(audio.content)) as wav:
        frames = wav.getnframes()
        samples = list(struct.iter_unpack("<h", wav.readframes(frames)))
    assert frames == 48000
    assert max(range(frames), key=lambda index: abs(samples[index][0])) == 47500

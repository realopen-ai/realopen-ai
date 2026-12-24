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


def tone(seconds, amplitude, hiss=0):
    rate = 48000
    return b"".join(
        struct.pack(
            "<h",
            round(
                amplitude * math.sin(2 * math.pi * 440 * index / rate)
                + hiss * math.sin(2 * math.pi * 3111 * index / rate)
            ),
        )
        for index in range(round(rate * seconds))
    )


def shorten(client, source, **options):
    data = {"noise": "off", "normalize": "false", "pauses": "natural", **options}
    response = client.post(
        "/api/studio/audio-enhance/upload",
        files={"file": ("talk.wav", source, "audio/wav")},
        data=data,
    )
    assert response.status_code == 200, response.text
    clip = response.json()
    audio = client.get(clip["audio_url"])
    with wave.open(io.BytesIO(audio.content)) as wav:
        frames = wav.getnframes()
        samples = [value for (value,) in struct.iter_unpack("<h", wav.readframes(frames))]
    assert clip["duration"] == pytest.approx(frames / 48000)
    return clip, samples


# Loud and quiet recordings, both with room noise during the pauses.
@pytest.mark.parametrize("voice,hiss", [(9000, 40), (600, 3)])
@pytest.mark.parametrize("pauses,kept", [("natural", 0.7), ("tight", 0.3)])
def test_long_pauses_are_shortened_and_speech_is_kept(client, voice, hiss, pauses, kept):
    pcm = tone(1, voice, hiss) + tone(3, 0, hiss) + tone(1, voice, hiss) + tone(0.25, 0, hiss)
    pcm += tone(1, voice, hiss)
    clip, samples = shorten(client, make_wav(pcm), pauses=pauses)
    assert clip["original_duration"] == pytest.approx(6.25)
    assert clip["duration"] == pytest.approx(3.25 + kept, abs=0.12)
    loud = sum(abs(value) > voice / 2 for value in samples)
    source = [value for (value,) in struct.iter_unpack("<h", pcm)]
    assert loud == pytest.approx(sum(abs(value) > voice / 2 for value in source), rel=0.02)


def test_pauses_can_be_shortened_together_with_the_other_enhancements(client):
    pcm = tone(1, 1200, 8) + tone(3, 0, 8) + tone(1, 1200, 8)
    clip, samples = shorten(client, make_wav(pcm), noise="light", normalize="true")
    assert clip["normalized"] is True and clip["duration"] < 3
    assert max(samples) > 1200


def test_silence_at_both_ends_is_shortened(client):
    clip, _ = shorten(client, make_wav(tone(3, 0, 8) + tone(2, 3000, 8) + tone(3, 0, 8)))
    assert clip["duration"] == pytest.approx(3.4, abs=0.15)


def test_a_silent_recording_keeps_its_length(client):
    clip, _ = shorten(client, make_wav(b"\0\0" * 96000))
    assert clip["duration"] == clip["original_duration"] == 2


def test_at_least_one_enhancement_is_required(client):
    response = client.post(
        "/api/studio/audio-enhance/upload",
        files={"file": ("a.wav", sample_wav(100), "audio/wav")},
        data={"noise": "off", "normalize": "false"},
    )
    assert response.status_code == 422

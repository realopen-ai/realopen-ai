"""Real FFmpeg extraction with a deterministic ASR substitute; no model download."""

import asyncio
import io
import shutil
import subprocess
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI, UploadFile
import httpx
import numpy as np
import pytest

from app.api import transcription as api
from app.services.media import (
    studio_transcription as service,
    studio_audio,
    converter as media_converter,
)
from app.services.video import studio as studio_video
from app.voice.remote import RemoteAsrEngine


class Lock:
    released = False

    def release(self):
        self.released = True


@pytest.fixture
def environment(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg unavailable")
    monkeypatch.setattr(service, "root", lambda: tmp_path / "transcripts")
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "audio")
    monkeypatch.setattr(studio_video, "root", lambda: tmp_path / "video")
    monkeypatch.setattr(media_converter, "root", lambda: tmp_path / "uploads")
    monkeypatch.setattr(service.settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(service.settings, "VOICE_RUNTIME_URL", "")
    monkeypatch.setattr(
        type(service.settings),
        "get_voice_config",
        lambda self: SimpleNamespace(
            asr=SimpleNamespace(
                model="test-asr", provider="qwen3-asr", revision="fixed", runtime="mlx", language=""
            )
        ),
    )
    locks = []

    async def lock():
        value = Lock()
        locks.append(value)
        return value

    monkeypatch.setattr(service.diffusion, "_lock", lock)
    return tmp_path, locks


@pytest.fixture(scope="module")
def wav(tmp_path_factory):
    path = tmp_path_factory.mktemp("transcribe-audio") / "long.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=8000",
            "-t",
            "61",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    return path.read_bytes()


class Engine:
    def __init__(self):
        self.chunks = []
        self.cancelled = 0

    def set_language(self, language):
        self.language = language

    async def start_stream(self):
        pass

    async def feed_audio(self, pcm):
        self.chunks.append(pcm)

    async def finish_stream(self):
        return "مرحبا hello " + str(len(self.chunks))

    async def cancel(self):
        self.cancelled += 1


async def submit(wav):
    return await service.create(upload=UploadFile(io.BytesIO(wav), filename="../../voice.wav"))


@pytest.mark.asyncio
async def test_bounded_chunks_offsets_cleanup_and_editable_exports(environment, wav, monkeypatch):
    engine = Engine()
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed" and record["name"] == "voice.wav"
    assert [len(chunk) for chunk in engine.chunks] == [960000, 960000, 32000]
    assert [(chunk["start"], chunk["end"]) for chunk in record["chunks"]] == [
        (0, 30),
        (30, 60),
        (60, 61),
    ]
    assert record["text"] == " ".join(chunk["text"] for chunk in record["chunks"])
    assert all(lock.released for lock in environment[1])
    assert not (service.folder(job["id"]) / "source").exists()
    assert not (service.folder(job["id"]) / "audio.pcm").exists()
    assert not list(media_converter.root().iterdir())
    assert "text" not in service.history()[0] and "spec" not in service.public(record)
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        edited = "Edited العربية <script>alert(1)</script>"
        response = await client.put(f"/api/studio/transcripts/{job['id']}", json={"text": edited})
        assert response.status_code == 200 and response.json()["edited"]
        txt = await client.get(f"/api/studio/transcripts/{job['id']}/export?format=txt")
        assert txt.text == edited and txt.headers["content-type"].startswith("text/plain")
        assert txt.headers["x-content-type-options"] == "nosniff"
        data = await client.get(f"/api/studio/transcripts/{job['id']}/export?format=json")
        assert (
            data.json()["text"] == edited
            and "chunks" not in data.json()
            and "spec" not in data.json()
        )
        assert (
            await client.get(f"/api/studio/transcripts/{job['id']}/export?format=html")
        ).status_code == 422
        assert (await client.post("/api/studio/transcripts", json={})).status_code == 422
        assert (
            await client.post(
                "/api/studio/transcripts", json={"audio_id": str(uuid4()), "video_id": str(uuid4())}
            )
        ).status_code == 422
        assert (await client.delete(f"/api/studio/transcripts/{job['id']}")).status_code == 200


@pytest.mark.asyncio
async def test_cancellation_waits_for_inference_before_unlock_and_cleanup(
    environment, wav, monkeypatch
):
    started = asyncio.Event()
    finish = asyncio.Event()
    engine = Engine()

    async def slow():
        started.set()
        await finish.wait()
        return "Done"

    engine.finish_stream = slow
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await started.wait()
    assert service.cancel(job["id"])["state"] == "cancelling"
    await asyncio.sleep(0.3)
    assert not environment[1][0].released and (service.folder(job["id"]) / "source").exists()
    with pytest.raises(Exception):
        service.update(job["id"], "Invalid while active")
    finish.set()
    await service._tasks[job["id"]]
    assert service.read(job["id"])["state"] == "cancelled"
    assert environment[1][0].released and engine.cancelled
    assert not (service.folder(job["id"]) / "source").exists()


@pytest.mark.asyncio
async def test_saved_speech_source_is_not_modified(environment, wav, monkeypatch):
    clip = studio_audio.save("Hello", "anna", wav)
    original = studio_audio.read(clip["id"])
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    job = await service.create(audio_id=clip["id"])
    await service._tasks[job["id"]]
    assert service.read(job["id"])["state"] == "completed"
    assert studio_audio.read(clip["id"]) == original


@pytest.mark.asyncio
async def test_silent_video_rejected_and_audio_video_accepted(environment, monkeypatch):
    path = environment[0] / "silent.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=24",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(path),
        ],
        check=True,
    )
    source = await studio_video.publish(path)
    with pytest.raises(ValueError, match="audio track"):
        await service.create(video_id=source["id"])
    with pytest.raises(ValueError, match="exactly one"):
        await service.create(audio_id=uuid4(), video_id=uuid4())
    path = environment[0] / "sound.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    source = await studio_video.publish(path)
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    job = await service.create(video_id=source["id"])
    await service._tasks[job["id"]]
    assert service.read(job["id"])["state"] == "completed"


@pytest.mark.asyncio
async def test_worker_error_is_redacted_and_staging_removed(environment, wav, monkeypatch):
    engine = Engine()

    async def fail():
        raise RuntimeError("secret /private/internal/file")

    engine.finish_stream = fail
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "failed" and "secret" not in record["message"]
    assert not (service.folder(job["id"]) / "audio.pcm").exists()
    assert all(lock.released for lock in environment[1])


def test_orphan_recovery_and_path_guards(environment):
    ident = str(uuid4())
    directory = service.folder(ident)
    directory.mkdir(parents=True)
    service.write(
        {
            "id": ident,
            "name": "Orphan",
            "state": "running",
            "text": "partial",
            "created_at": "2026-12-04T00:00:00Z",
        }
    )
    (directory / "source").write_bytes(b"private")
    (directory / "audio.pcm").write_bytes(b"private")
    assert service.history()[0]["state"] == "failed" and not (directory / "source").exists()
    with pytest.raises(ValueError):
        service.folder("../outside")
    (directory / "record.json").unlink()
    (directory / "record.json").symlink_to(environment[0] / "outside")
    with pytest.raises(ValueError):
        service.read(ident)


@pytest.mark.asyncio
async def test_config_only_requires_asr_not_tts(monkeypatch):
    monkeypatch.setattr(
        api,
        "get_voice_status",
        AsyncMock(
            return_value={
                "enabled": True,
                "ready": False,
                "asr": {"valid": True},
                "tts": {"valid": False},
            }
        ),
    )
    monkeypatch.setattr(api.media_ffmpeg, "inventory", lambda: ({"pcm_s16le"}, set()))
    assert (await api.config())["ready"] is True


@pytest.mark.asyncio
async def test_remote_asr_uses_extended_timeout_only_when_requested(monkeypatch):
    calls = []

    class Client:
        def __init__(self, timeout):
            calls.append(timeout)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"text": "hello"})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    for value in (SimpleNamespace(), SimpleNamespace(inference_timeout=300)):
        engine = RemoteAsrEngine(value)
        await engine.start_stream()
        await engine.feed_audio(b"\x00\x00")
        assert await engine.finish_stream() == "hello"
    assert calls == [45, 300]


@pytest.mark.asyncio
async def test_native_asr_holds_hardware_until_cancelled_inference_finishes(
    environment, monkeypatch
):
    import ast
    from pathlib import Path
    from fastapi import HTTPException

    code = ast.parse((Path(__file__).parents[2] / "scripts/host-runtime-server.py").read_text())
    node = next(
        value
        for value in code.body
        if isinstance(value, ast.AsyncFunctionDef) and value.name == "transcribe"
    )
    node.decorator_list = []
    started = asyncio.Event()
    finish = asyncio.Event()
    engine = Engine()

    async def slow():
        started.set()
        await finish.wait()
        return "Finished"

    engine.finish_stream = slow
    namespace = {
        "asyncio": asyncio,
        "HTTPException": HTTPException,
        "Request": object,
        "asr": engine,
        "asr_lock": asyncio.Lock(),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "native-asr", "exec"), namespace)

    async def stream():
        yield b"\x00\x00"

    task = asyncio.create_task(namespace["transcribe"](SimpleNamespace(stream=stream)))
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not environment[1][0].released
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert environment[1][0].released and engine.cancelled == 1

    async def invalid():
        yield b"odd"

    with pytest.raises(HTTPException) as failure:
        await namespace["transcribe"](SimpleNamespace(stream=invalid))
    assert failure.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "asr,healthy,expected",
    [
        ({"provider": "qwen3-asr", "model": "asr", "loaded": False}, True, True),
        ({"valid": False}, True, False),
        ({"provider": "qwen3-asr", "loaded": False}, False, False),
    ],
)
async def test_native_readiness_accepts_lazy_models_but_not_unhealthy_hosts(
    monkeypatch, asr, healthy, expected
):
    monkeypatch.setattr(
        api,
        "get_voice_status",
        AsyncMock(return_value={"enabled": True, "ready": healthy, "asr": asr}),
    )
    monkeypatch.setattr(api.media_ffmpeg, "inventory", lambda: ({"pcm_s16le"}, set()))
    assert (await api.config())["ready"] is expected


@pytest.mark.asyncio
async def test_subtitle_job_replays_edits_and_exports_after_reload(environment, wav, monkeypatch):
    engine = Engine()
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="speech.wav"), subtitles=True
    )
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed" and record["subtitle_timing"] == "estimated"
    assert record["cues"] and all(len(chunk) <= 12.2 * 32000 for chunk in engine.chunks)
    assert record["preview"]["kind"] == "audio"
    assert not (service.folder(job["id"]) / "source").exists()
    assert not (service.folder(job["id"]) / "audio.pcm").exists()
    assert (service.folder(job["id"]) / "preview.wav").is_file()
    assert "cues" not in service.history()[0]
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        url = f"/api/studio/transcripts/{job['id']}"
        response = await client.get(url)
        assert response.json()["preview_url"] == url + "/preview"
        preview = await client.get(url + "/preview", headers={"Range": "bytes=0-43"})
        assert preview.status_code == 206 and preview.content.startswith(b"RIFF")
        assert preview.headers["x-content-type-options"] == "nosniff"
        cues = [dict(id="edited", start=0.5, end=2.25, text="Edited العربية <script>")]
        updated = await client.put(url, json={"cues": cues})
        assert updated.status_code == 200 and updated.json()["text"] == "Edited العربية <script>"
        assert (await client.get(url)).json()["cues"] == cues
        srt = await client.get(url + "/export?format=srt")
        vtt = await client.get(url + "/export?format=vtt")
        assert "00:00:00,500 --> 00:00:02,250" in srt.text
        assert vtt.text.startswith("WEBVTT\n\n") and "&lt;script&gt;" in vtt.text
        assert "cues" in (await client.get(url + "/export?format=json")).json()
        assert (await client.put(url, json={"text": "desynchronized"})).status_code == 409
        assert (
            await client.put(url, json={"cues": [dict(id="bad", start=5, end=1, text="wrong")]})
        ).status_code == 409
        assert (await client.get(url)).json()["cues"] == cues
        assert (await client.put(url, json={"cues": [], "text": "ambiguous"})).status_code == 422
        await client.delete(url)
        assert (await client.get(url + "/preview")).status_code == 404


@pytest.mark.asyncio
async def test_subtitle_cancellation_cleans_preview_and_keeps_original_source(
    environment, wav, monkeypatch
):
    entered = asyncio.Event()
    release = asyncio.Event()

    class Slow(Engine):
        async def finish_stream(self):
            entered.set()
            await release.wait()
            return "partial subtitle"

    engine = Slow()
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="speech.wav"), subtitles=True
    )
    await entered.wait()
    service.cancel(job["id"])
    await asyncio.sleep(0.25)
    assert not environment[1][0].released
    release.set()
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "cancelled"
    assert not any(
        (service.folder(job["id"]) / name).exists()
        for name in ("source", "audio.pcm", "preview.wav")
    )


@pytest.mark.asyncio
async def test_saved_video_subtitles_preserve_original_and_video_preview(environment, monkeypatch):
    path = environment[0] / "subtitle-video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "2.2",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    asset = await studio_video.publish(path)
    before = studio_video.file(asset["id"]).read_bytes()
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    job = await service.create(video_id=asset["id"], subtitles=True)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed" and record["preview"]["kind"] == "video"
    assert record["cues"] and record["cues"][-1]["end"] <= record["duration"]
    assert studio_video.file(asset["id"]).read_bytes() == before
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/studio/transcripts/{job['id']}/preview")
        assert response.status_code == 200 and response.headers["content-type"].startswith(
            "video/mp4"
        )
        assert response.content == before
        await client.delete(f"/api/studio/transcripts/{job['id']}")
    assert studio_video.file(asset["id"]).read_bytes() == before


@pytest.mark.asyncio
async def test_subtitle_offsets_include_delayed_video_audio(environment, monkeypatch):
    path = environment[0] / "delayed-audio.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=24",
            "-itsoffset",
            "0.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    asset = await studio_video.publish(path)
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    job = await service.create(video_id=asset["id"], subtitles=True)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed"
    assert 0.25 <= record["cues"][0]["start"] <= 0.6
    assert record["cues"][-1]["end"] <= record["duration"]


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["mlx", "torch-cpu", "torch-cuda"])
async def test_word_aligned_subtitles_run_after_recognition_and_keep_punctuation(
    environment, wav, monkeypatch, backend
):
    class English(Engine):
        async def finish_stream(self):
            return "Hello, world!"

    engine = English()

    def create_engine(spec):
        assert spec.language == "English"
        return engine

    monkeypatch.setattr(service, "create_asr_engine", create_engine)
    monkeypatch.setattr(
        service.alignment,
        "status",
        AsyncMock(
            return_value={
                "eligible": True,
                "installed": True,
                "backend": backend,
                "model": service.alignment.specification(backend)["model"],
            }
        ),
    )
    batches = []

    async def align(segments, language):
        import base64

        assert language == "English"
        assert all(lock.released for lock in environment[1])
        assert engine.cancelled == len(engine.chunks) + 1
        assert (
            sum(len(base64.b64decode(segment["audio"])) for segment in segments)
            <= service.CHUNK_BYTES
        )
        batches.append(segments)
        return [
            [
                {"text": "Hello", "start": 0.1, "end": 0.4},
                {"text": "world", "start": 0.4, "end": 0.8},
            ]
            for _ in segments
        ]

    monkeypatch.setattr(service.alignment, "align", align)
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="speech.wav"),
        subtitles=True,
        timing_method="aligned",
        alignment_language="English",
    )
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed" and record["subtitle_timing"] == "aligned"
    assert record["alignment"]["model"] == service.alignment.specification(backend)["model"]
    assert record["alignment"]["backend"] == backend
    assert record["alignment"]["aligned_chunks"] == len(record["chunks"])
    assert record["alignment"]["estimated_chunks"] == 0 and not record["alignment_warning"]
    assert len(batches) >= 3
    assert record["cues"][0]["start"] == 0.1
    assert all(cue["text"] == "Hello, world!" for cue in record["cues"])
    assert (await api.export(job["id"], "json")).body.find(b'"aligned"') != -1
    service.update(job["id"], cues=record["cues"])
    assert service.read(job["id"])["subtitle_timing"] == "edited"


@pytest.mark.asyncio
async def test_alignment_failure_retains_transcript_and_labels_estimated_cues(
    environment, wav, monkeypatch
):
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    monkeypatch.setattr(
        service.alignment, "status", AsyncMock(return_value={"eligible": True, "installed": True})
    )
    monkeypatch.setattr(
        service.alignment, "align", AsyncMock(side_effect=RuntimeError("private traceback"))
    )
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="speech.wav"),
        subtitles=True,
        timing_method="aligned",
        alignment_language="English",
    )
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed" and record["text"] and record["cues"]
    assert record["subtitle_timing"] == "estimated" and record["alignment_warning"]
    assert record["alignment"]["estimated_chunks"] == len(record["chunks"])
    assert "private traceback" not in str(service.public(record))


@pytest.mark.asyncio
async def test_alignment_cancellation_removes_private_audio(environment, wav, monkeypatch):
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: Engine())
    monkeypatch.setattr(
        service.alignment, "status", AsyncMock(return_value={"eligible": True, "installed": True})
    )
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def align(*args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(service.alignment, "align", align)
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="speech.wav"),
        subtitles=True,
        timing_method="aligned",
        alignment_language="English",
    )
    await entered.wait()
    service.cancel(job["id"])
    await service._tasks[job["id"]]
    assert cancelled.is_set() and service.read(job["id"])["state"] == "cancelled"
    assert not any(
        (service.folder(job["id"]) / name).exists()
        for name in ("source", "audio.pcm", "preview.wav")
    )


@pytest.mark.asyncio
async def test_unsupported_alignment_language_rejected_before_copying_media(
    environment, wav, monkeypatch
):
    upload = AsyncMock()
    monkeypatch.setattr(media_converter, "upload", upload)
    with pytest.raises(ValueError, match="spoken language"):
        await service.create(
            upload=UploadFile(io.BytesIO(wav), filename="speech.wav"),
            subtitles=True,
            timing_method="aligned",
            alignment_language="Arabic",
        )
    upload.assert_not_called()


@pytest.mark.asyncio
async def test_long_audio_is_cut_in_pauses_and_none_is_lost(environment, monkeypatch, tmp_path):
    rate = 16000
    time = np.arange(70 * rate) / rate
    speech = (8000 * np.sin(2 * np.pi * 220 * time)).astype("<i2")
    for pause in (12, 24, 47):
        speech[int(pause * rate) : int((pause + 0.5) * rate)] = 0
    path = tmp_path / "speech.wav"
    with wave.open(str(path), "wb") as target:
        target.setparams((1, 2, rate, 0, "NONE", ""))
        target.writeframes(speech.tobytes())
    engine = Engine()
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(path.read_bytes())
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed"
    assert b"".join(engine.chunks) == speech.tobytes()
    starts = [chunk["start"] for chunk in record["chunks"]]
    assert starts[0] == 0 and 24 <= starts[1] <= 24.5 and 47 <= starts[2] <= 47.5
    assert len(starts) == 3


def test_only_finished_sentences_end_a_line():
    assert service.joined("", "One") == "One"
    assert service.joined("One", "") == "One"
    assert service.joined("We met the", "farmers.") == "We met the farmers."
    assert service.joined("We left.", "Then it rained") == "We left.\nThen it rained"
    assert service.joined("هل وصلت؟", "نعم") == "هل وصلت؟\nنعم"
    assert service.joined("cue", "cue", lines=True) == "cue\ncue"


class Flaky(Engine):
    """Fails the second piece ``failures`` times."""

    def __init__(self, failures):
        super().__init__()
        self.failures = failures

    async def finish_stream(self):
        if len(self.chunks) >= 2 and self.failures:
            self.failures -= 1
            raise service.AsrError("runtime restarting")
        return f"Part {len(self.chunks)}."


@pytest.mark.asyncio
async def test_a_piece_that_fails_is_tried_again(environment, wav, monkeypatch):
    engine = Flaky(failures=2)
    monkeypatch.setattr(service, "RETRY_DELAYS", (0, 0, 0))
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert record["state"] == "completed"
    # The same audio was sent again, and no piece is missing or repeated.
    assert engine.chunks[1] == engine.chunks[2] == engine.chunks[3]
    assert [(c["start"], c["end"]) for c in record["chunks"]] == [(0, 30), (30, 60), (60, 61)]
    assert all(lock.released for lock in environment[1])


@pytest.mark.asyncio
async def test_a_lasting_failure_ends_and_keeps_the_text_so_far(environment, wav, monkeypatch):
    engine = Flaky(failures=99)
    monkeypatch.setattr(service, "RETRY_DELAYS", (0, 0, 0))
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await service._tasks[job["id"]]
    record = service.read(job["id"])
    assert (record["state"], record["text"]) == ("failed", "Part 1.")
    assert len(engine.chunks) == 1 + 4


@pytest.mark.asyncio
async def test_cancelling_does_not_wait_for_the_next_try(environment, wav, monkeypatch):
    monkeypatch.setattr(service, "RETRY_DELAYS", (60,))
    engine = Flaky(failures=99)
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    while len(engine.chunks) < 2:
        await asyncio.sleep(0.01)
    service.cancel(job["id"])
    await asyncio.wait_for(service._tasks[job["id"]], timeout=5)
    assert service.read(job["id"])["state"] == "cancelled"


@pytest.mark.asyncio
async def test_cancelling_during_a_piece_that_fails_still_cancels(environment, wav, monkeypatch):
    started = asyncio.Event()

    class Busy(Engine):
        async def finish_stream(self):
            started.set()
            await asyncio.sleep(0.5)
            raise service.AsrError("runtime stopped")

    engine = Busy()
    monkeypatch.setattr(service, "RETRY_DELAYS", (0, 0, 0))
    monkeypatch.setattr(service, "create_asr_engine", lambda spec: engine)
    job = await submit(wav)
    await started.wait()
    service.cancel(job["id"])
    await asyncio.wait_for(service._tasks[job["id"]], timeout=5)
    assert service.read(job["id"])["state"] == "cancelled"
    assert len(engine.chunks) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("chosen,expected", [("fr", "French"), ("auto", None), (None, "")])
async def test_a_recording_is_read_in_the_chosen_language(
    environment, wav, monkeypatch, chosen, expected
):
    specs = []
    monkeypatch.setattr(
        service, "create_asr_engine", lambda spec: specs.append(spec.language) or Engine()
    )
    job = await service.create(
        upload=UploadFile(io.BytesIO(wav), filename="voice.wav"), language=chosen
    )
    await service._tasks[job["id"]]
    assert specs == [expected]


@pytest.mark.asyncio
@pytest.mark.parametrize("sent,expected", [("Arabic", "Arabic"), ("", None)])
async def test_the_host_service_uses_the_language_it_is_sent(environment, sent, expected):
    import ast
    from pathlib import Path
    from fastapi import HTTPException

    code = ast.parse((Path(__file__).parents[2] / "scripts/host-runtime-server.py").read_text())
    node = next(value for value in code.body if getattr(value, "name", "") == "transcribe")
    node.decorator_list = []
    engine = Engine()
    names = {
        "asyncio": asyncio,
        "HTTPException": HTTPException,
        "Request": object,
        "asr": engine,
        "asr_lock": asyncio.Lock(),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "native-asr", "exec"), names)

    async def stream():
        yield b"\x00\x00"

    await names["transcribe"](SimpleNamespace(stream=stream), language=sent)
    assert engine.language == expected

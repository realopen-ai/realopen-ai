"""Exact-duration parent jobs, bounded model calls, and checkpoint recovery."""

import asyncio
import base64
import io
import json
import shutil
import subprocess
from unittest.mock import AsyncMock
from uuid import uuid4

from PIL import Image
import pytest

from app.api import video as api
from app.services.video import (
    studio as studio_video,
    continuation as video_continuation,
    generation as video_generation,
    jobs as jobs,
    runtime as video_runtime,
)
from app.services.video.host import HostGenerate, HostContinue
from app.services.video.inference.catalog import MODEL
from pydantic import ValidationError


@pytest.fixture(scope="module")
def encoded(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    folder = tmp_path_factory.mktemp("sequence-media")
    result = {}
    for frames in (24, 25, 48, 49):
        path = folder / f"{frames}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:size=1152x720:rate=24",
                "-frames:v",
                str(frames),
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ],
            check=True,
        )
        result[frames] = path
    return result


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_video, "root", lambda: tmp_path / "assets")
    monkeypatch.setattr(jobs, "root", lambda: tmp_path / "jobs")
    image = io.BytesIO()
    Image.new("RGB", (768, 480), "blue").save(image, "PNG")
    return tmp_path, image.getvalue()


async def finished(job):
    await jobs._tasks[job["id"]]
    return jobs.read(job["id"])


async def source_clip(path):
    return await studio_video.publish(
        path, origin="generated", recipe={"model": MODEL, "output": "720p", "prompt": "Motion"}
    )


def decoded_hashes(path):
    text = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-an", "-f", "framemd5", "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [
        line.split(",")[-1].strip()
        for line in text.splitlines()
        if line and not line.startswith("#")
    ]


@pytest.mark.asyncio
async def test_ten_second_generation_is_one_asset_with_five_bounded_calls(
    isolated, encoded, monkeypatch
):
    calls = []
    percent = []

    async def events(operation, **payload):
        calls.append((operation, payload))
        for step in (1, 8):
            yield {"event": "progress", "step": step, "steps": 8, "message": "Sampling"}
            percent.append(jobs.read(ident)["percent"])
        yield {"event": "status", "message": "Decoding"}
        percent.append(jobs.read(ident)["percent"])
        yield {
            "event": "done",
            "video": base64.b64encode(encoded[payload["seconds"] * 24].read_bytes()).decode(),
        }

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "generate", {"model": MODEL, "prompt": "Motion", "seconds": 10, "seed": 42}, isolated[1]
    )
    ident = job["id"]
    result = await finished(job)
    assert result["state"] == "completed", result
    asset = result["result"]
    assert (
        abs(asset["duration"] - 10) < 0.005
        and await video_continuation.frame_count(studio_video.file(asset["id"])) == 240
    )
    assert [name for name, _ in calls] == [
        "generate",
        "continue",
        "continue",
        "continue",
        "continue",
    ]
    assert [payload["seed"] for _, payload in calls] == [42, 43, 44, 45, 46]
    assert all(payload["seconds"] <= 2 for _, payload in calls)
    assert calls[0][1]["exact_frames"] is True and "image" in calls[0][1]
    assert all("video" in payload and "image" not in payload for _, payload in calls[1:])
    assert all(a <= b for a, b in zip(percent, percent[1:]))
    assert len(studio_video.history()["items"]) == 1 and len(asset["recipe"]["segments"]) == 5
    assert not result["can_resume"] and not (jobs.folder(ident) / "segments").exists()
    assert not (jobs.folder(ident) / "source.png").exists()


@pytest.mark.asyncio
async def test_extension_adds_requested_time_and_preserves_source_frames(
    isolated, encoded, monkeypatch
):
    source = await source_clip(encoded[48])
    original = studio_video.file(source["id"]).read_bytes()
    calls = []

    async def events(operation, **payload):
        calls.append((operation, payload))
        yield {
            "event": "done",
            "video": base64.b64encode(encoded[payload["seconds"] * 24].read_bytes()).decode(),
        }

    monkeypatch.setattr(video_runtime, "events", events)
    result = await finished(
        jobs.create(
            "continue",
            {
                "model": MODEL,
                "source_id": source["id"],
                "prompt": "Motion",
                "seconds": 5,
                "seed": 7,
            },
        )
    )
    assert result["state"] == "completed", result
    asset = result["result"]
    assert abs(asset["duration"] - 7) < 0.005
    assert [payload["seconds"] for _, payload in calls] == [2, 2, 1]
    assert all(name == "continue" for name, _ in calls)
    assert [payload["seed"] for _, payload in calls] == [7, 8, 9]
    assert asset["recipe"]["new_frames"] == 120 and asset["recipe"]["source_frames"] == 48
    assert decoded_hashes(studio_video.file(asset["id"]))[:48] == decoded_hashes(encoded[48])
    assert studio_video.file(source["id"]).read_bytes() == original
    assert len(studio_video.history()["items"]) == 2


@pytest.mark.asyncio
async def test_failed_segment_resumes_without_regenerating_saved_work(
    isolated, encoded, monkeypatch
):
    calls = []
    fail = True

    async def events(operation, **payload):
        calls.append(payload["seed"])
        if fail and payload["seed"] == 43:
            raise RuntimeError("Temporary worker failure")
        yield {
            "event": "done",
            "video": base64.b64encode(encoded[payload["seconds"] * 24].read_bytes()).decode(),
        }

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "generate", {"model": MODEL, "prompt": "Motion", "seconds": 5, "seed": 42}, isolated[1]
    )
    result = await finished(job)
    assert result["state"] == "failed" and result["can_resume"]
    directory = jobs.folder(job["id"])
    checkpoint = json.loads((directory / "sequence.json").read_text())
    assert len(checkpoint["completed"]) == 1 and not studio_video.history()["items"]
    assert (directory / "source.png").exists() and (directory / "segments/000.mp4").exists()
    # The restart audit keeps committed segments and marks the orphan resumable.
    result["state"] = "running"
    jobs.write(result)
    assert jobs.history()[0]["can_resume"]
    fail = False
    await jobs.retry(job["id"])
    result = await finished(job)
    assert result["state"] == "completed" and result["attempts"] == 2, result
    assert calls == [42, 43, 43, 44]
    assert abs(result["result"]["duration"] - 5) < 0.005
    assert [entry["seed"] for entry in result["result"]["recipe"]["segments"]] == [42, 43, 44]


@pytest.mark.asyncio
async def test_cancelled_job_can_resume_completed_segments(isolated, encoded, monkeypatch):
    started = asyncio.Event()
    cancel = True
    calls = []
    cleaned = asyncio.Event()

    async def events(operation, **payload):
        calls.append(payload["seed"])
        if cancel and payload["seed"] == 43:
            try:
                started.set()
                yield {"event": "status", "message": "Sampling"}
                await asyncio.Event().wait()
            finally:
                cleaned.set()
        yield {
            "event": "done",
            "video": base64.b64encode(encoded[payload["seconds"] * 24].read_bytes()).decode(),
        }

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "generate", {"model": MODEL, "prompt": "Motion", "seconds": 5, "seed": 42}, isolated[1]
    )
    await started.wait()
    result = await jobs.cancel(job["id"])
    assert result["state"] == "cancelled" and result["can_resume"] and cleaned.is_set()
    cancel = False
    await jobs.retry(job["id"])
    result = await finished(job)
    assert result["state"] == "completed" and calls == [42, 43, 43, 44]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["source.png", "segments/000.mp4"])
async def test_modified_saved_inputs_are_never_sent_back_to_the_model(
    isolated, encoded, monkeypatch, name
):
    calls = []

    async def events(operation, **payload):
        calls.append(payload["seed"])
        if payload["seed"] == 43:
            raise RuntimeError("Stopped")
        yield {"event": "done", "video": base64.b64encode(encoded[48].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "generate", {"model": MODEL, "prompt": "Motion", "seconds": 5, "seed": 42}, isolated[1]
    )
    await finished(job)
    (jobs.folder(job["id"]) / name).write_bytes(b"changed")
    await jobs.retry(job["id"])
    result = await finished(job)
    assert result["state"] == "failed" and "changed" in result["message"]
    assert calls == [42, 43] and not studio_video.history()["items"]


@pytest.mark.asyncio
async def test_extension_resume_uses_snapshot_after_source_deletion(isolated, encoded, monkeypatch):
    source = await source_clip(encoded[48])
    fail = True
    calls = []

    async def events(operation, **payload):
        calls.append(payload["seed"])
        if fail and payload["seed"] == 43:
            raise RuntimeError("Stopped")
        yield {
            "event": "done",
            "video": base64.b64encode(encoded[payload["seconds"] * 24].read_bytes()).decode(),
        }

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "continue",
        {"model": MODEL, "prompt": "Motion", "source_id": source["id"], "seconds": 5, "seed": 42},
    )
    await finished(job)
    assert (jobs.folder(job["id"]) / "source-input.mp4").exists()
    await asyncio.to_thread(studio_video.delete, source["id"])
    fail = False
    await jobs.retry(job["id"])
    result = await finished(job)
    assert result["state"] == "completed" and calls == [42, 43, 43, 44], result
    assert (
        abs(result["result"]["duration"] - 7) < 0.005 and len(studio_video.history()["items"]) == 1
    )


@pytest.mark.asyncio
async def test_legacy_base_frame_is_trimmed_to_exact_duration(isolated, encoded, monkeypatch):
    async def events(*args, **kwargs):
        yield {"event": "done", "video": base64.b64encode(encoded[25].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    result = await finished(
        jobs.create("generate", {"prompt": "Motion", "seconds": 1, "seed": 42}, isolated[1])
    )
    assert result["state"] == "completed" and abs(result["result"]["duration"] - 1) < 0.005
    assert await video_continuation.frame_count(studio_video.file(result["result"]["id"])) == 24


@pytest.mark.parametrize("seconds", [0, 31, 1.5, True])
def test_public_durations_reject_invalid_whole_seconds(seconds):
    with pytest.raises(ValidationError):
        api.Generate(prompt="Motion", image="png", seconds=seconds)
    with pytest.raises(ValidationError):
        api.Continue(prompt="Motion", source_id=uuid4(), seconds=seconds)


def test_native_host_remains_bounded_to_two_seconds():
    with pytest.raises(ValidationError):
        HostGenerate(prompt="Motion", image="png", seconds=10)
    with pytest.raises(ValidationError):
        HostContinue(prompt="Motion", video="mp4", seed=42, seconds=10)


@pytest.mark.asyncio
async def test_long_requests_require_continuation_capability(monkeypatch):
    monkeypatch.setattr(video_generation.settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(type(video_generation.settings), "is_module_enabled", lambda *args: True)
    monkeypatch.setattr(
        video_runtime,
        "status",
        AsyncMock(
            return_value={
                "eligible": True,
                "installed": True,
                "models": [{"id": MODEL, "continuation": False}],
            }
        ),
    )
    with pytest.raises(video_generation.VideoUnavailable, match="Long videos"):
        await video_generation.submit(prompt="Motion", image="png", seconds=10)


@pytest.mark.asyncio
async def test_completed_jobs_cannot_be_retried(isolated, encoded, monkeypatch):
    async def events(*args, **kwargs):
        yield {"event": "done", "video": base64.b64encode(encoded[24].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create("generate", {"prompt": "Motion", "seconds": 1, "seed": 42}, isolated[1])
    await finished(job)
    with pytest.raises(ValueError, match="cannot be resumed"):
        await jobs.retry(job["id"])


@pytest.mark.asyncio
async def test_concurrent_resume_only_starts_one_worker(isolated, encoded, monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()
    failing = True
    calls = []

    async def events(operation, **payload):
        calls.append(payload["seed"])
        if failing:
            raise RuntimeError("Stopped")
        started.set()
        await release.wait()
        yield {"event": "done", "video": base64.b64encode(encoded[24].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create("generate", {"prompt": "Motion", "seconds": 1, "seed": 42}, isolated[1])
    await finished(job)
    failing = False
    results = await asyncio.gather(
        jobs.retry(job["id"]), jobs.retry(job["id"]), return_exceptions=True
    )
    assert sum(isinstance(result, ValueError) for result in results) == 1
    await started.wait()
    release.set()
    result = await finished(job)
    assert result["state"] == "completed" and calls == [42, 42]


@pytest.mark.asyncio
async def test_uploaded_portrait_video_is_fitted_and_audio_retained(isolated, encoded, monkeypatch):
    path = isolated[0] / "portrait.webm"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=180x320:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "2",
            "-c:v",
            "libvpx-vp9",
            "-threads",
            "1",
            "-c:a",
            "libopus",
            str(path),
        ],
        check=True,
    )
    source = await studio_video.publish(path, name="Local portrait", media_type="video/webm")
    original = studio_video.file(source["id"]).read_bytes()

    async def events(operation, **payload):
        assert operation == "continue" and payload["video"]
        yield {"event": "done", "video": base64.b64encode(encoded[24].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    result = await finished(
        jobs.create(
            "continue",
            {
                "model": MODEL,
                "source_id": source["id"],
                "prompt": "Motion",
                "seconds": 1,
                "seed": 42,
            },
        )
    )
    assert result["state"] == "completed", result
    output = result["result"]
    frames = round(source["duration"] * 24) + 24
    assert output["audio"] and output["width"] == 1152 and output["height"] == 720
    assert abs(output["duration"] - frames / 24) < 0.005
    assert await video_continuation.frame_count(studio_video.file(output["id"])) == frames
    assert studio_video.file(source["id"]).read_bytes() == original
    audio = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(studio_video.file(output["id"])),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    import numpy as np

    samples = np.frombuffer(audio, dtype="<i2").astype(float)
    assert np.abs(samples[4000:8000]).mean() > 100
    assert np.abs(samples[-4000:]).mean() < 1
    # The normalized result remains eligible for another extension, including audio.
    assert video_continuation.supported_asset(output)


@pytest.mark.asyncio
async def test_silent_upload_remains_silent_and_normalizes_only_working_copy(
    isolated, encoded, monkeypatch
):
    source = await studio_video.publish(encoded[25], name="Silent upload")
    original = studio_video.file(source["id"]).read_bytes()

    async def events(operation, **payload):
        yield {"event": "done", "video": base64.b64encode(encoded[24].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    result = await finished(
        jobs.create(
            "continue",
            {
                "model": MODEL,
                "source_id": source["id"],
                "prompt": "Motion",
                "seconds": 1,
                "seed": 42,
            },
        )
    )
    assert result["state"] == "completed", result
    assert not result["result"]["audio"]
    assert await video_continuation.frame_count(studio_video.file(result["result"]["id"])) == 49
    assert studio_video.file(source["id"]).read_bytes() == original

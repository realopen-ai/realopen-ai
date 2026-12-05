"""Frame-exact continuation, source preservation, transport and worker contracts."""

import asyncio
import base64
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import video as api
from app.agent.tools.video_gen import VideoGenTool
from app.services.video import (
    studio as studio_video,
    continuation,
    generation as video_generation,
    jobs,
    runtime as video_runtime,
)
from app.services.video.inference.catalog import MODEL


def asset(**changes):
    return {
        "origin": "generated",
        "width": 1152,
        "height": 720,
        "audio": False,
        "duration": 25 / 24,
        "recipe": {"model": MODEL, "output": "720p"},
        **changes,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"duration": 0.5},
        {"duration": 30},
        {"duration": float("nan")},
    ],
)
def test_sources_outside_duration_budget_are_rejected(changes):
    assert not continuation.supported_asset(asset(**changes))


def test_duration_limit_and_repeated_continuation():
    assert continuation.supported_asset(asset(duration=29), 1)
    assert not continuation.supported_asset(asset(duration=29), 2)
    assert continuation.supported_asset(
        asset(recipe={"model": MODEL, "output": "720p", "operation": "continue"})
    )


@pytest.fixture
def media(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    monkeypatch.setattr(studio_video, "root", lambda: tmp_path / "assets")
    monkeypatch.setattr(jobs, "root", lambda: tmp_path / "jobs")
    paths = []
    for name, pattern, frames in (
        ("source", "testsrc2=size=1152x720:rate=24", 25),
        ("extension", "color=c=blue:size=1152x720:rate=24", 24),
        ("duplicate", "color=c=blue:size=1152x720:rate=24", 25),
    ):
        path = tmp_path / (name + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                pattern,
                "-frames:v",
                str(frames),
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(path),
            ],
            check=True,
        )
        paths.append(path)
    return paths


async def publish(source):
    return await studio_video.publish(
        source,
        origin="generated",
        recipe={
            "model": MODEL,
            "output": "720p",
            "upscaler": "lanczos",
            "prompt": "Continue the motion",
        },
    )


def hashes(path):
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-an", "-f", "framemd5", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        line.split(",")[-1].strip()
        for line in result.stdout.splitlines()
        if line and not line.startswith("#")
    ]


@pytest.mark.asyncio
async def test_queue_appends_exactly_new_frames_and_preserves_original(media, monkeypatch):
    source = await publish(media[0])
    original = studio_video.file(source["id"]).read_bytes()
    seen = []

    async def events(operation, **payload):
        seen.append((operation, payload))
        yield {"event": "done", "video": base64.b64encode(media[1].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "continue",
        {"source_id": source["id"], "prompt": "Continue", "seconds": 1, "seed": 43, "model": MODEL},
    )
    await jobs._tasks[job["id"]]
    record = jobs.read(job["id"])
    assert record["state"] == "completed", record
    result = record["result"]
    assert result["id"] != source["id"]
    assert abs(result["duration"] - 49 / 24) < 0.005
    assert result["recipe"]["source_frames"] == 25 and result["recipe"]["new_frames"] == 24
    assert result["recipe"]["conditioning_frames"] == 17 and result["recipe"]["seed"] == 43
    assert await continuation.frame_count(studio_video.file(result["id"])) == 49
    assert studio_video.file(source["id"]).read_bytes() == original
    decoded = hashes(studio_video.file(result["id"]))
    assert decoded[:25] == hashes(media[0])
    assert decoded[25:] == hashes(media[1])
    assert seen[0][0] == "continue" and "image" not in seen[0][1]
    assert base64.b64decode(seen[0][1]["video"])
    assert not any(
        (jobs.folder(job["id"]) / name).exists()
        for name in ("context.mp4", "result.mp4", "joined.mp4")
    )


@pytest.mark.asyncio
async def test_duplicate_context_frame_fails_instead_of_publishing_a_seam(media, monkeypatch):
    source = await publish(media[0])

    async def events(*args, **kwargs):
        yield {"event": "done", "video": base64.b64encode(media[2].read_bytes()).decode()}

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "continue", {"source_id": source["id"], "prompt": "Continue", "seconds": 1, "seed": 43}
    )
    await jobs._tasks[job["id"]]
    record = jobs.read(job["id"])
    assert record["state"] == "failed" and "frame count" in record["message"]
    assert len(studio_video.history()["items"]) == 1
    assert not (jobs.folder(job["id"]) / "context.mp4").exists()


@pytest.mark.asyncio
async def test_cancellation_cleans_context_and_pending_source_cannot_be_deleted(media, monkeypatch):
    source = await publish(media[0])
    started, cleaned = asyncio.Event(), asyncio.Event()

    async def events(*args, **kwargs):
        try:
            started.set()
            yield {"event": "status", "message": "Sampling"}
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    monkeypatch.setattr(video_runtime, "events", events)
    job = jobs.create(
        "continue", {"source_id": source["id"], "prompt": "Continue", "seconds": 1, "seed": 43}
    )
    await started.wait()
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    with TestClient(app) as client:
        assert client.delete(f"/api/studio/video/assets/{source['id']}").status_code == 409
    result = await jobs.cancel(job["id"])
    assert result["state"] == "cancelled" and cleaned.is_set()
    assert not (jobs.folder(job["id"]) / "context.mp4").exists()
    assert studio_video.file(source["id"]).exists()


def test_api_requires_capability_and_valid_source_uuid(monkeypatch):
    monkeypatch.setattr(api.settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(type(api.settings), "is_module_enabled", lambda *args: True)
    ready = {"eligible": True, "installed": True, "models": [{"id": MODEL, "continuation": True}]}
    monkeypatch.setattr(video_runtime, "status", AsyncMock(return_value=ready))
    inspect = AsyncMock()
    monkeypatch.setattr(continuation, "inspect", inspect)
    created = []
    monkeypatch.setattr(
        jobs, "create", lambda op, params: created.append((op, params)) or {"id": "job"}
    )
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    with TestClient(app) as client:
        body = {"source_id": str(uuid4()), "prompt": "Continue", "seconds": 2, "seed": 43}
        assert client.post("/api/studio/video/continue", json=body).status_code == 202
        assert created[0][0] == "continue" and created[0][1]["source_id"] == body["source_id"]
        assert (
            client.post(
                "/api/studio/video/continue", json={**body, "source_id": "../../secret"}
            ).status_code
            == 422
        )
        assert (
            client.post("/api/studio/video/continue", json={**body, "prompt": " "}).status_code
            == 422
        )
        ready["models"][0]["continuation"] = False
        assert client.post("/api/studio/video/continue", json=body).status_code == 409
    assert len(created) == 1 and inspect.await_count == 1


@pytest.mark.asyncio
async def test_chat_routes_existing_video_to_continuation(monkeypatch):
    ident = str(uuid4())
    submit = AsyncMock(return_value={"id": "job"})
    monkeypatch.setattr(video_generation, "submit_continuation", submit)
    monkeypatch.setattr(
        jobs,
        "wait",
        AsyncMock(
            return_value={
                "id": ident,
                "name": "Extended",
                "media_url": f"/api/studio/video/assets/{ident}/media",
                "width": 1152,
                "height": 720,
                "duration": 4,
                "recipe": {"operation": "continue"},
            }
        ),
    )
    result = await VideoGenTool().execute(
        prompt="Continue camera movement", video_id=ident, seconds=2
    )
    assert result.success and submit.call_args.kwargs["source_id"] == ident
    assert result.tool_call.gen_results[0]["recipe"]["operation"] == "continue"
    invalid = await VideoGenTool().execute(
        prompt="Continue", video_id="https://example.test/video.mp4"
    )
    assert not invalid.success and invalid.failure_kind == "validation"


@pytest.mark.parametrize("seconds", [1, 2])
def test_worker_uses_temporal_prefix_and_exports_only_new_frames(tmp_path, monkeypatch, seconds):
    path = Path(__file__).parents[1] / "app/services/video/inference/worker.py"
    spec = importlib.util.spec_from_file_location("continuation_worker", path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    captured = {}
    output = []

    class Reader:
        def get_meta_data(self):
            return {"fps": 24, "size": (768, 480)}

        def __iter__(self):
            return iter([np.full((480, 768, 3), 10, dtype=np.uint8)] * 17)

        def close(self):
            captured["closed"] = True

    class Writer:
        def __init__(self, target, **kwargs):
            Path(target).write_bytes(b"mp4")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def append_data(self, frame):
            output.append((frame.shape, int(frame[0, 0, 0])))

    imageio = ModuleType("imageio")
    v2 = ModuleType("imageio.v2")

    def reader(path, **kwargs):
        assert kwargs["input_params"] == ["-protocol_whitelist", "file,pipe", "-f", "mov"]
        return Reader()

    v2.get_reader = reader
    v2.get_writer = Writer
    imageio.v2 = v2
    monkeypatch.setitem(sys.modules, "imageio", imageio)
    monkeypatch.setitem(sys.modules, "imageio.v2", v2)
    mx = ModuleType("mlx.core")
    mx.set_memory_limit = lambda *args: None
    mx.set_cache_limit = lambda *args: None
    mlx = ModuleType("mlx")
    mlx.core = mx
    monkeypatch.setitem(sys.modules, "mlx", mlx)
    monkeypatch.setitem(sys.modules, "mlx.core", mx)

    class Pipeline:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, **kwargs):
            captured.update(kwargs)
            return np.stack(
                [np.full((480, 768, 3), 10, dtype=np.uint8)] * 17
                + [np.full((480, 768, 3), 200, dtype=np.uint8)] * (seconds * 24)
            )

    pipeline = ModuleType("low_memory")
    pipeline.LowMemoryPipeline = Pipeline
    monkeypatch.setitem(sys.modules, "low_memory", pipeline)
    import psutil

    monkeypatch.setattr(
        psutil,
        "virtual_memory",
        lambda: SimpleNamespace(available=16 * 1024**3, total=16 * 1024**3),
    )
    monkeypatch.setattr(psutil, "swap_memory", lambda: SimpleNamespace(sout=0))
    monkeypatch.setattr(
        psutil, "Process", lambda: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=1024**3))
    )
    events = []
    monkeypatch.setattr(worker, "emit", lambda **event: events.append(event))
    worker.generate(
        tmp_path,
        {
            "operation": "continue",
            "backend": "mlx",
            "model": MODEL,
            "prompt": "Motion",
            "seconds": seconds,
            "seed": 43,
            "video": base64.b64encode(b"context").decode(),
        },
    )
    assert captured["video"].shape == (17, 480, 768, 3) and captured["image"] is None
    assert captured["num_frames"] == 17 + seconds * 24 and captured["num_steps"] == 8
    assert len(output) == seconds * 24 and all(
        shape == (720, 1152, 3) and color == 200 for shape, color in output
    )
    assert captured["closed"] and events[-1]["event"] == "done"


@pytest.mark.parametrize("profile,supported", [("apple_large", True), ("nvidia_large", False)])
def test_continuation_capability_is_explicit_and_model_specific(monkeypatch, profile, supported):
    monkeypatch.setattr(video_runtime, "reason", lambda *args: "")
    monkeypatch.setattr(video_runtime, "eligible", lambda *args: True)
    monkeypatch.setattr(video_runtime, "installed", lambda *args: False)
    choices = video_runtime.local_status(profile)["models"]
    assert next(entry for entry in choices if entry["id"] == MODEL)["continuation"] is supported
    assert all(not entry["continuation"] for entry in choices if entry["id"] != MODEL)


@pytest.mark.asyncio
async def test_unsupported_runtime_rejects_continuation_before_taking_hardware_lock(monkeypatch):
    monkeypatch.setattr(video_runtime, "eligible", lambda *args: True)
    lock = AsyncMock()
    monkeypatch.setattr(video_runtime.diffusion, "_lock", lock)
    with pytest.raises(ValueError, match="2B MLX"):
        await anext(video_runtime.local_events("continue", profile="nvidia_medium", model=MODEL))
    lock.assert_not_awaited()


def test_restart_recovery_removes_all_continuation_staging_files(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "root", lambda: tmp_path)
    ident = str(uuid4())
    directory = jobs.folder(ident)
    directory.mkdir()
    jobs.write(
        {
            "id": ident,
            "state": "running",
            "operation": "continue",
            "parameters": {"source_id": str(uuid4())},
            "message": "Joining",
            "created_at": "2026-01-01T00:00:00+00:00",
            "result": None,
        }
    )
    names = ("context.mp4", "result.mp4", "joined.mp4", "concat-source.mp4", "concat.txt")
    for name in names:
        (directory / name).write_bytes(b"partial")
    assert jobs.history()[0]["state"] == "failed"
    assert all(not (directory / name).exists() for name in names)


@pytest.mark.parametrize(
    "changes",
    [
        {"origin": "upload"},
        {"origin": "edit"},
        {"audio": True},
        {"width": 768},
        {"recipe": {"model": "unknown"}},
    ],
)
def test_local_and_edited_sources_can_be_normalized(changes):
    assert continuation.supported_asset(asset(**changes))

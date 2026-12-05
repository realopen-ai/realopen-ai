"""Chat video source trust, queue lifecycle and shared readiness checks."""

import asyncio
import base64
import io
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image
from app.agent.tools.video_gen import VideoGenTool
from app.agent.tools import tool_defaults
from app.services import video_generation as generation, video_jobs as jobs, video_runtime
from app.services.video_inference.catalog import MODEL


@pytest.fixture
def generated(monkeypatch):
    ident = str(uuid4())
    asset = {
        "id": ident,
        "name": "A moving cat",
        "width": 1152,
        "height": 720,
        "duration": 49 / 24,
        "recipe": {"seed": 42, "model": MODEL},
        "media_url": f"/api/studio/video/assets/{ident}/media",
    }
    submit = AsyncMock(return_value={"id": "owned-job"})
    wait = AsyncMock(return_value=asset)
    monkeypatch.setattr(generation, "submit", submit)
    monkeypatch.setattr(jobs, "wait", wait)
    return submit, wait


@pytest.mark.asyncio
async def test_attached_image_yields_persistable_video_receipt_and_live_progress(generated):
    submit, wait = generated

    async def finish(ident, callback):
        callback({"stage": "Denoising", "step": 2, "steps": 8})
        return wait.return_value

    wait.side_effect = finish
    queue = asyncio.Queue()
    result = await VideoGenTool().execute(
        prompt="A cat turns its head",
        reference_image=1,
        _images=["data:image/png;base64,cG5n"],
        seed=42,
        _chat_model="local-chat",
        _event_queue=queue,
        _parent_tool_call_id="parent",
    )
    assert result.success
    assert submit.call_args.kwargs["image"] == "cG5n"
    assert submit.call_args.kwargs["chat_model"] == "local-chat"
    assert result.tool_call.type.value == "video_gen"
    receipt = json.loads(result.output)
    assert receipt["media_url"].startswith("/api/studio/video/assets/")
    assert receipt["recipe"]["seed"] == 42 and "data" not in receipt
    assert result.tool_call.gen_results[0]["id"] == receipt["id"]
    event = queue.get_nowait()
    assert event["id"] == "parent" and event["progress"]["completed"] == 2


@pytest.mark.asyncio
async def test_generated_image_is_resolved_only_from_application_owned_context(generated):
    result = await VideoGenTool().execute(
        prompt="Camera pans", image_id="frame-id", _generated_images={"frame-id": "trusted-image"}
    )
    assert result.success
    assert generated[0].call_args.kwargs["image"] == "trusted-image"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "args",
    [
        {},
        {"reference_image": True},
        {"reference_image": 2},
        {"image_id": "forged"},
        {"image_id": "https://example.test/a.png"},
        {"reference_image": 1, "image_id": "frame"},
        {"reference_image": 1, "seconds": True},
        {"reference_image": 1, "seconds": 31},
        {"reference_image": 1, "seed": -1},
        {"reference_image": 1, "seed": True},
        {"reference_image": 1, "model": "forged"},
        {"reference_image": 1, "prompt": " "},
    ],
)
async def test_invalid_arguments_never_start_a_job(generated, args):
    result = await VideoGenTool().execute(**{"prompt": "Motion", **args}, _images=["png"])
    assert not result.success and result.failure_kind == "validation"
    generated[0].assert_not_awaited()


@pytest.mark.asyncio
async def test_runtime_failure_is_an_execution_error(generated):
    generated[1].side_effect = RuntimeError("Not enough memory")
    result = await VideoGenTool().execute(prompt="Motion", reference_image=1, _images=["png"])
    assert not result.success and result.failure_kind == "execution"
    assert result.tool_call.error == "Not enough memory"


@pytest.mark.asyncio
async def test_wait_propagates_failure_and_progress(monkeypatch):
    rows = iter(
        [
            {"state": "running", "message": "Working", "step": 1, "steps": 8},
            {"state": "failed", "message": "Worker stopped"},
        ]
    )
    monkeypatch.setattr(jobs, "read", lambda _: next(rows))
    updates = []
    with pytest.raises(RuntimeError, match="Worker stopped"):
        await jobs.wait("job", updates.append)
    assert updates[0]["step"] == 1


@pytest.mark.asyncio
async def test_chat_cancellation_cancels_owned_queue_job(monkeypatch):
    monkeypatch.setattr(jobs, "read", lambda _: {"state": "running", "message": "Working"})
    cancel = AsyncMock()
    monkeypatch.setattr(jobs, "cancel", cancel)
    started = asyncio.Event()
    task = asyncio.create_task(jobs.wait("owned-job", lambda _: started.set()))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    cancel.assert_awaited_once_with("owned-job")


@pytest.mark.asyncio
async def test_shared_submit_validates_readiness_and_releases_chat_before_queuing(monkeypatch):
    from app.services.images import generation as image_gen

    monkeypatch.setattr(generation.settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(type(generation.settings), "is_module_enabled", lambda *args: True)
    status = AsyncMock(return_value={"eligible": True, "installed": True})
    monkeypatch.setattr(video_runtime, "status", status)
    calls = []

    async def release(model):
        calls.append(("release", model))

    monkeypatch.setattr(image_gen, "release_chat_memory", release)
    monkeypatch.setattr(
        jobs, "create", lambda op, params, image: calls.append((op, params, image)) or {"id": "job"}
    )
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32)).save(buffer, "PNG")
    image = base64.b64encode(buffer.getvalue()).decode()
    await generation.submit(prompt="Motion", image=image, chat_model="chat")
    assert calls[0] == ("release", "chat")
    assert calls[1][1]["model"] == MODEL and calls[1][2].startswith(b"\x89PNG")
    status.return_value["installed"] = False
    with pytest.raises(generation.VideoUnavailable):
        await generation.submit(prompt="Motion", image=image, chat_model="chat")
    assert len(calls) == 2


def test_video_intent_loads_both_generation_tools():
    assert "video" in tool_defaults.default_tags("use_video_gen")
    assert "animate" in tool_defaults.default_tags("use_image_gen")

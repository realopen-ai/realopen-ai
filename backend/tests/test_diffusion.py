"""Isolation, hardware configuration, lifecycle, host transport, and offline inference."""

import asyncio
import base64
import io
import json
from contextlib import aclosing
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from app.services.images import diffusion

MODEL = "diffusers:stabilityai/sd-turbo"


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(diffusion, "environment", lambda: tmp_path)
    monkeypatch.setattr(diffusion, "host_url", lambda: "")
    monkeypatch.setattr(diffusion.settings, "HARDWARE_PROFILE", "nvidia_small")
    monkeypatch.setattr(diffusion, "cached_specification", diffusion.specification)
    return tmp_path


def test_profiles_have_pinned_revisions_and_cpu_is_unavailable():
    assert not diffusion.specifications("cpu_small")
    for profile in ("apple_medium", "apple_large", "nvidia_small", "nvidia_xlarge"):
        for ident, spec in diffusion.specifications(profile).items():
            assert ident.startswith(("diffusers:", "mflux:")) and len(spec["revision"]) == 40
            assert spec["steps"] > 0 and spec["width"] % 8 == 0


def test_install_marker_tracks_model_configuration(local, monkeypatch):
    monkeypatch.setattr(diffusion, "runtime_ready", lambda: True)
    assert not diffusion.installed(MODEL)
    monkeypatch.setattr(diffusion, "hf_home", lambda: local)
    (local / "weights").write_bytes(b"abc")
    diffusion.marker(MODEL).write_text(
        json.dumps({"snapshot": str(local), "files": {"weights": 3}})
    )
    assert diffusion.installed(MODEL)
    (local / "weights").unlink()
    assert not diffusion.installed(MODEL)
    assert not diffusion.installed("diffusers:unknown")


@pytest.mark.asyncio
async def test_subprocess_is_killed_when_cancelled(local, monkeypatch):
    class Process:
        returncode = None
        stdin = type("Stdin", (), {"close": lambda self: None})()
        stdout = type("Stdout", (), {"readline": AsyncMock(side_effect=asyncio.CancelledError)})()
        killed = False

        def kill(self):
            self.killed = True

        async def wait(self):
            self.returncode = -9

    process = Process()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    with pytest.raises(asyncio.CancelledError):
        async with aclosing(diffusion._process(["worker"])) as stream:
            await anext(stream)
    assert process.killed


@pytest.mark.asyncio
async def test_generation_uses_offline_worker_and_releases_lock(local, monkeypatch):
    monkeypatch.setattr(diffusion, "installed", lambda *args: True)
    payloads = []

    async def process(command, payload, **kwargs):
        payloads.append(payload)
        yield {"event": "done", "image": "cG5n"}

    monkeypatch.setattr(diffusion, "_process", process)
    events = [
        event async for event in diffusion.local_events("generate", MODEL, prompt="heart", seed=7)
    ]
    assert events[-1]["event"] == "done"
    assert payloads[0]["device"] == "cuda" and payloads[0]["seed"] == 7
    assert payloads[0]["operation"] == "generate"
    lock = await asyncio.wait_for(diffusion._lock(), 1)
    lock.release()


@pytest.mark.asyncio
async def test_missing_install_never_starts_worker(local, monkeypatch):
    process = AsyncMock()
    monkeypatch.setattr(diffusion, "_process", process)
    with pytest.raises(RuntimeError, match="Install this image model"):
        async for _ in diffusion.local_events("generate", MODEL):
            pass
    process.assert_not_called()


@pytest.mark.asyncio
async def test_png_validation_and_metadata(local, monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (512, 512)).save(buffer, "PNG")

    async def events(*args, **kwargs):
        yield {
            "event": "done",
            "image": base64.b64encode(buffer.getvalue()).decode(),
            "seed": 9,
            "width": 512,
            "height": 512,
        }

    monkeypatch.setattr(diffusion, "events", events)
    result = await diffusion.generate("heart", MODEL)
    assert result["seed"] == 9 and result["image"] == buffer.getvalue()


@pytest.mark.asyncio
async def test_worker_failure_is_not_a_success(local, monkeypatch):
    monkeypatch.setattr(diffusion, "installed", lambda *args: True)

    async def process(*args, **kwargs):
        yield {"event": "error", "message": "Not enough GPU memory"}

    monkeypatch.setattr(diffusion, "_process", process)
    with pytest.raises(RuntimeError, match="GPU memory"):
        async for _ in diffusion.local_events("generate", MODEL):
            pass


@pytest.mark.asyncio
async def test_timeout_kills_the_worker(local, monkeypatch):
    class Process:
        returncode = None
        stdin = type("Stdin", (), {"close": lambda self: None})()
        killed = False

        async def read(self):
            await asyncio.sleep(60)

        def kill(self):
            self.killed = True

        async def wait(self):
            self.returncode = -9

    process = Process()
    process.stdout = type("Stdout", (), {"readline": process.read})()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    with pytest.raises(RuntimeError, match="timed out"):
        async with aclosing(diffusion._process(["worker"], timeout=0.01)) as stream:
            await anext(stream)
    assert process.killed


@pytest.mark.asyncio
async def test_generation_queue_serializes_workers(local, monkeypatch):
    monkeypatch.setattr(diffusion, "installed", lambda *args: True)
    active = 0
    peak = 0

    async def process(*args, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        yield {"event": "done", "image": "cG5n"}

    monkeypatch.setattr(diffusion, "_process", process)

    async def run():
        return [event async for event in diffusion.local_events("generate", MODEL)]

    await asyncio.gather(run(), run())
    assert peak == 1


@pytest.mark.asyncio
async def test_host_transport_propagates_profile_and_failure(local, monkeypatch):
    import httpx

    monkeypatch.setattr(diffusion, "host_url", lambda: "http://host")

    def respond(request):
        assert request.url.path == "/v1/images/generate"
        body = json.loads(request.content)
        assert body["profile"] == "nvidia_small" and body["model"] == MODEL
        return httpx.Response(
            200,
            text=json.dumps({"event": "error", "message": "Not enough GPU memory"}) + "\n",
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        diffusion.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(RuntimeError, match="GPU memory"):
        async for _ in diffusion.events("generate", MODEL):
            pass


def test_progress_counts_actual_scheduler_timesteps(monkeypatch):
    from types import SimpleNamespace
    from app.services.images import diffusion_worker

    events = []
    monkeypatch.setattr(diffusion_worker, "emit", lambda event, **kwargs: events.append(kwargs))
    pipeline = SimpleNamespace(scheduler=SimpleNamespace(timesteps=[1, 2, 3]))
    callback_kwargs = {}
    assert diffusion_worker.report_step(pipeline, 2, None, callback_kwargs) is callback_kwargs
    assert events[-1]["completed"] == events[-1]["total"] == 3


@pytest.mark.asyncio
async def test_img2img_host_payload_contains_normalized_source_and_strength(local, monkeypatch):
    monkeypatch.setattr(diffusion, "installed", lambda *args: True)
    payloads = []

    async def process(command, payload, **kwargs):
        payloads.append(payload)
        yield {"event": "done", "image": "cG5n"}

    monkeypatch.setattr(diffusion, "_process", process)
    buffer = io.BytesIO()
    Image.new("RGB", (32, 16)).save(buffer, "PNG")
    events = [
        e
        async for e in diffusion.local_events(
            "generate",
            MODEL,
            prompt="a house",
            image=base64.b64encode(buffer.getvalue()).decode(),
            strength=0.5,
        )
    ]
    assert events[-1]["event"] == "done"
    assert payloads[0]["strength"] == 0.5
    with Image.open(io.BytesIO(base64.b64decode(payloads[0]["image"]))) as image:
        assert image.size == (512, 512)


@pytest.mark.asyncio
@pytest.mark.parametrize("capability", ["img2img", "inpainting"])
async def test_outdated_host_cannot_silently_ignore_image_inputs(local, monkeypatch, capability):
    import httpx

    monkeypatch.setattr(diffusion, "host_url", lambda: "http://host")
    paths = []

    def respond(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"installed": True})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        diffusion.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(RuntimeError, match="outdated"):
        async for _ in diffusion.events(
            "generate",
            MODEL,
            image="input",
            **({"mask": "mask"} if capability == "inpainting" else {}),
        ):
            pass
    assert paths == ["/v1/images/status"]


@pytest.mark.asyncio
@pytest.mark.parametrize("model", [MODEL, "mflux:lesliemore/z-image-turbo-nsfw-v2-GGUF"])
async def test_current_host_keeps_source_and_mask_in_request(local, monkeypatch, model):
    import httpx

    monkeypatch.setattr(diffusion, "host_url", lambda: "http://host")
    paths = []

    def respond(request):
        paths.append(request.url.path)
        if request.url.path.endswith("status"):
            return httpx.Response(
                200,
                json={
                    "installed": True,
                    "capabilities": {
                        "img2img": True,
                        "inpainting": True,
                        "inpainting_version": diffusion.INPAINTING_VERSION,
                    },
                },
            )
        body = json.loads(request.content)
        assert (
            body["image"] == "source" and body["mask"] == "selection" and body["strength"] == 0.85
        )
        return httpx.Response(200, text='{"event":"done","image":"output"}\n')

    original = httpx.AsyncClient
    monkeypatch.setattr(
        diffusion.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    events = [
        e
        async for e in diffusion.events(
            "generate", model, image="source", mask="selection", strength=0.85
        )
    ]
    assert events[-1]["event"] == "done"
    assert paths == ["/v1/images/status", "/v1/images/generate"]


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_version", [None, 1, 2])
async def test_legacy_mlx_inpainting_host_is_rejected_before_generation(
    local, monkeypatch, legacy_version
):
    import httpx

    monkeypatch.setattr(diffusion, "host_url", lambda: "http://host")

    def respond(request):
        assert request.url.path.endswith("/status")
        return httpx.Response(
            200,
            json={
                "capabilities": {
                    "img2img": True,
                    "inpainting": True,
                    "inpainting_version": legacy_version,
                }
            },
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        diffusion.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(RuntimeError, match="outdated"):
        await anext(
            diffusion.events(
                "generate",
                "mflux:lesliemore/z-image-turbo-nsfw-v2-GGUF",
                image="source",
                mask="mask",
            )
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "colour,full,error",
    [("blue", True, None), ("red", True, "unchanged"), ("blue", False, "unpainted")],
)
async def test_local_inpainting_normalizes_once_and_reuses_working_bytes(
    local, monkeypatch, colour, full, error
):
    from app.services.images import input as image_input

    monkeypatch.setattr(diffusion, "installed", lambda *args: True)
    source = io.BytesIO()
    Image.new("RGB", (256, 256), "red").save(source, "PNG")
    mask = io.BytesIO()
    selection = Image.new("L", (256, 256), 255)
    if not full:
        selection.putpixel((0, 0), 0)
    selection.save(mask, "PNG")
    output = io.BytesIO()
    Image.new("RGB", (256, 256), colour).save(output, "PNG")
    calls = []
    original = image_input.normalize

    def normalize(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(image_input, "normalize", normalize)

    async def process(command, payload, **kwargs):
        assert base64.b64decode(payload["image"]) == source.getvalue()
        yield {
            "event": "done",
            "image": base64.b64encode(output.getvalue()).decode(),
            "width": 256,
            "height": 256,
            "seed": 42,
        }

    monkeypatch.setattr(diffusion, "_process", process)

    async def generate():
        result = await diffusion.generate(
            "a blue object",
            MODEL,
            image=base64.b64encode(source.getvalue()).decode(),
            mask=base64.b64encode(mask.getvalue()).decode(),
            seed=42,
            strength=1,
            options={"width": 256, "height": 256, "steps": 1, "upscaler": "none"},
        )
        assert result["image"] == output.getvalue()

    if error:
        with pytest.raises(RuntimeError, match=error):
            await generate()
    else:
        await generate()
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_generation_lock_is_shared_across_runtime_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(diffusion, "environment", lambda: tmp_path / "first-runtime")
    first = await diffusion._lock()
    monkeypatch.setattr(diffusion, "environment", lambda: tmp_path / "second-runtime")
    waiting = asyncio.create_task(diffusion._lock())
    try:
        await asyncio.sleep(0.02)
        assert not waiting.done()
        first.release()
        second = await asyncio.wait_for(waiting, 1)
        second.release()
    finally:
        first.release()
        if not waiting.done():
            waiting.cancel()


@pytest.mark.parametrize("operation", ["install", "generate", "upscale"])
@pytest.mark.parametrize("error_type", [ValueError, RuntimeError, OSError])
def test_host_stream_errors_keep_internal_details_in_logs(
    monkeypatch, caplog, operation, error_type
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.services.images import diffusion_host

    secret = "/private/models/checkpoint: secret-access-token"

    async def events(*args, **kwargs):
        yield {"event": "status", "message": "Preparing image worker"}
        raise error_type(secret)

    monkeypatch.setattr(diffusion, "local_events", events)
    app = FastAPI()
    app.include_router(diffusion_host.router)
    with TestClient(app) as client:
        response = client.post(f"/v1/images/{operation}", json={"model": MODEL})
    assert response.status_code == 200
    result = [json.loads(line) for line in response.text.splitlines()]
    assert result[0]["event"] == "status"
    assert result[-1] == {
        "event": "error",
        "message": {
            "install": "Image model installation failed. Please try again.",
            "generate": "Image generation failed. Please try again.",
            "upscale": "Image enhancement failed. Please try again.",
        }[operation],
    }
    assert secret not in response.text
    assert secret in caplog.text
    assert any(record.exc_info for record in caplog.records)

"""Contract tests for model discovery, explicit routing and the legacy image API."""

import asyncio
import base64
import io
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image

from app.services.images import ollama_image, diffusion, generation as image_gen

MODEL = "x/flux2-klein:4b"


def png():
    out = io.BytesIO()
    Image.new("RGB", (512, 512), "red").save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


@pytest.fixture
def server(monkeypatch):
    state = {
        "version": "0.32.5",
        "requests": [],
        "events": [
            {"completed": 1, "total": 4},
            {"done": True, "model": MODEL, "image": png()},
        ],
    }

    def respond(request):
        state["requests"].append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": MODEL, "digest": "sha256:model"}, {"name": "vision:4b"}]},
            )
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": state["version"]})
        if request.url.path == "/api/show":
            model = json.loads(request.content)["model"]
            return httpx.Response(
                200,
                json={"capabilities": ["image"] if model == MODEL else ["vision", "completion"]},
            )
        if request.url.path == "/api/generate":
            payload = json.loads(request.content)
            assert payload["model"] == MODEL and payload["options"]["seed"] == 42
            assert payload["width"] == payload["height"] == 512 and payload["steps"] == 4
            if state.get("stream") is not None:
                return httpx.Response(200, stream=state["stream"])
            return httpx.Response(
                200, content="".join(json.dumps(event) + "\n" for event in state["events"])
            )
        raise AssertionError(request.url)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        ollama_image.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(respond), **kw),
    )
    monkeypatch.setattr(ollama_image.settings, "OLLAMA_BASE_URL", "http://ollama.test")

    class Lock:
        released = False

        def release(self):
            self.released = True

    state["lock"] = Lock()
    monkeypatch.setattr(diffusion, "_lock", AsyncMock(return_value=state["lock"]))
    return state


@pytest.mark.asyncio
async def test_capabilities_identify_generators_not_vision_models(server):
    entries = await ollama_image.models()
    assert [entry["id"] for entry in entries] == [MODEL]
    assert entries[0]["backend"] == "ollama" and entries[0]["available"]
    assert not entries[0]["img2img"] and not entries[0]["inpainting"]


@pytest.mark.asyncio
async def test_removed_runtime_still_lists_installed_weights_but_cannot_generate(server):
    server["version"] = "0.32.14"
    entry = (await ollama_image.models())[0]
    assert entry["installed"] and not entry["available"]
    assert "0.32.6" in entry["unavailable_reason"]
    with pytest.raises(RuntimeError, match="0.32.14"):
        await ollama_image.generate("a mug", MODEL, seed=42)
    assert not any(request.url.path == "/api/generate" for request in server["requests"])


@pytest.mark.asyncio
async def test_compatible_runtime_returns_validated_image_and_progress(server):
    events = []
    result = await ollama_image.generate("a mug", MODEL, seed=42, on_progress=events.append)
    assert result["provider"] == "Ollama" and result["model"] == MODEL and result["seed"] == 42
    assert any(event.get("completed") == 1 for event in events)
    assert server["lock"].released
    with Image.open(io.BytesIO(result["image"])) as image:
        assert image.size == (512, 512)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "events,reason",
    [
        ([{"done": True}], "without returning"),
        ([{"image": "bad!", "done": True}], "invalid image"),
        ([{"error": "out of memory"}], "out of memory"),
        ([{"done": True, "model": "other:4b", "image": "bad"}], "different model"),
    ],
)
async def test_failed_results_cannot_be_published_and_release_lock(server, events, reason):
    server["events"] = events
    with pytest.raises(RuntimeError, match=reason):
        await ollama_image.generate("a mug", MODEL, seed=42)
    assert server["lock"].released


@pytest.mark.asyncio
async def test_source_images_are_rejected_instead_of_ignored(server):
    with pytest.raises(ValueError, match="text-to-image only"):
        await ollama_image.generate("an edit", MODEL, image=png())
    assert not any(request.url.path == "/api/generate" for request in server["requests"])


@pytest.mark.asyncio
async def test_oversized_and_malformed_image_streams_are_bounded():
    response = httpx.Response(200, content=b"x" * 28_100_001)
    with pytest.raises(RuntimeError, match="exceeded"):
        _ = [event async for event in ollama_image._events(response)]
    with pytest.raises(RuntimeError, match="invalid image event"):
        _ = [event async for event in ollama_image._events(httpx.Response(200, content=b"[]\n"))]


@pytest.mark.asyncio
async def test_catalogue_combines_backends_without_substituting_models(server, monkeypatch):
    monkeypatch.setattr(diffusion, "is_installed", AsyncMock(return_value=True))
    monkeypatch.setattr(image_gen.settings, "HARDWARE_PROFILE", "apple_medium")
    entries = await image_gen.catalogue()
    assert any(e["backend"] == "mlx" for e in entries)
    assert any(e["backend"] == "diffusers" for e in entries)
    assert any(e["id"] == MODEL and e["backend"] == "ollama" for e in entries)


@pytest.mark.asyncio
async def test_cancellation_closes_the_stream_and_releases_the_generation_lock(server):
    class BlockingStream(httpx.AsyncByteStream):
        entered = asyncio.Event()
        closed = False

        async def __aiter__(self):
            yield b'{"completed":1,"total":4}\n'
            self.entered.set()
            await asyncio.Future()

        async def aclose(self):
            self.closed = True

    stream = BlockingStream()
    server["stream"] = stream
    progress = []
    task = asyncio.create_task(
        ollama_image.generate("a mug", MODEL, seed=42, on_progress=progress.append)
    )
    await asyncio.wait_for(stream.entered.wait(), 2)
    assert any(event.get("completed") == 1 for event in progress)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stream.closed and server["lock"].released


@pytest.mark.asyncio
async def test_reserved_model_names_remain_owned_by_ollama(server):
    from unittest.mock import Mock

    client = Mock()
    client.post = AsyncMock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("POST", "http://ollama.test/api/show"),
            json={"capabilities": ["image"]},
        )
    )
    entry = await ollama_image._details(client, "diffusers:custom", "0.32.5")
    assert entry["id"] == "ollama:diffusers:custom"
    assert image_gen.backend_for(entry["id"]) == "ollama"
    assert ollama_image.name(entry["id"]) == "diffusers:custom"

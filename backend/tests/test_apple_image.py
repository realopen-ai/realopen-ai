"""Staged memory lifecycle, original preservation, provider routing and explicit enhancement."""

import asyncio
import base64
import io
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.services.images import apple_image, diffusion


def png(width=16, height=16):
    output = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(apple_image, "root", lambda: tmp_path)
    monkeypatch.setattr(diffusion, "environment", lambda: tmp_path)
    monkeypatch.setattr(apple_image, "installed", lambda: True)
    return tmp_path


def test_apple_defaults_and_other_hardware():
    for profile in ("apple_medium", "apple_large", "apple_xlarge"):
        spec = diffusion.specification(apple_image.MODEL, profile)
        assert (spec["width"], spec["height"], spec["steps"], spec["upscaler"]) == (
            768,
            768,
            9,
            "span",
        )
        assert diffusion.setup_entries(profile)[0]["provider"] == "mflux"
    assert apple_image.MODEL not in diffusion.specifications("nvidia_small")
    assert not diffusion.specifications("apple_small")


@pytest.mark.asyncio
async def test_stages_release_before_next_and_preserve_original(local, monkeypatch):
    calls = []
    active = []

    async def stage(runtime, payload, timeout):
        assert not active, "Heavy stages must never overlap"
        active.append(runtime)
        calls.append((runtime, payload["operation"]))
        try:
            if payload["operation"] == "encode":
                Path(payload["embedding"]).write_bytes(b"embedding")
            elif payload["operation"] == "generate":
                Path(payload["output"]).write_bytes(png(768, 768))
            else:
                Path(payload["output"]).write_bytes(png(3072, 3072))
            yield {"event": "progress", "stage": runtime}
        finally:
            active.pop()

    monkeypatch.setattr(apple_image, "_stage", stage)
    events = [
        e
        async for e in apple_image.local_events(
            "generate",
            apple_image.MODEL,
            prompt="a red mug",
            seed=42,
            profile="apple_medium",
        )
    ]
    assert calls == [("encoder", "encode"), ("mlx", "generate"), ("upscale", "upscale")]
    result = events[-1]
    assert (
        result["upscaler"] == "span" and result["width"] == 3072 and result["original_width"] == 768
    )
    with Image.open(io.BytesIO(base64.b64decode(result["original_data"]))) as original:
        assert original.size == (768, 768)
    assert not list(local.glob("image-job-*"))
    lock = await asyncio.wait_for(diffusion._lock(), 1)
    lock.release()


@pytest.mark.asyncio
async def test_real_esrgan_only_upscales_given_original(local, monkeypatch):
    operations = []
    original = png(16, 16)

    async def stage(runtime, payload, timeout):
        operations.append(payload["operation"])
        assert payload["upscaler"] == "realesrgan"
        assert Path(payload["input"]).read_bytes() == original
        Path(payload["output"]).write_bytes(png(64, 64))
        yield {"event": "progress"}

    monkeypatch.setattr(apple_image, "_stage", stage)
    events = [
        e
        async for e in apple_image.local_events(
            "upscale",
            apple_image.MODEL,
            image=base64.b64encode(original).decode(),
            upscaler="realesrgan",
            profile="apple_medium",
        )
    ]
    assert operations == ["upscale"]
    assert events[-1]["width"] == 64


@pytest.mark.asyncio
async def test_cancellation_cleans_job_and_releases_lock(local, monkeypatch):
    entered = asyncio.Event()

    async def stage(*args):
        entered.set()
        await asyncio.Future()
        yield

    monkeypatch.setattr(apple_image, "_stage", stage)

    async def run():
        return [
            e
            async for e in apple_image.local_events(
                "generate", apple_image.MODEL, prompt="mug", profile="apple_medium"
            )
        ]

    task = asyncio.create_task(run())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not list(local.glob("image-job-*"))
    lock = await asyncio.wait_for(diffusion._lock(), 1)
    lock.release()


def test_install_manifest_does_not_accept_outside_files(tmp_path, monkeypatch):
    monkeypatch.setattr(apple_image, "root", lambda: tmp_path)
    monkeypatch.setattr(apple_image, "runtime_ready", lambda stage: True)
    apple_image.assets().mkdir()
    (tmp_path / "outside").write_bytes(b"abc")
    (apple_image.assets() / "installed.json").write_text(
        json.dumps({"version": 1, "files": {"../outside": 3}})
    )
    assert not apple_image.installed()


@pytest.fixture
def client(monkeypatch):
    from app.api import images

    monkeypatch.setattr(images.settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(images.image_gen, "_providers_config", lambda: {})
    app = FastAPI()
    app.include_router(images.router)
    return TestClient(app), images


def test_enhancement_endpoint_rejects_already_enlarged_source(client, monkeypatch):
    api, images = client

    def unexpected(*args, **kwargs):
        raise AssertionError("Worker must not run")

    monkeypatch.setattr(images.diffusion, "events", unexpected)
    response = api.post(
        "/images/upscale", files={"file": ("large.png", png(3072, 3072), "image/png")}
    )
    assert response.status_code == 422
    assert "original" in response.json()["detail"]


def test_enhancement_endpoint_returns_new_image(client, monkeypatch):
    api, images = client

    async def events(operation, model, **kwargs):
        assert operation == "upscale" and kwargs["upscaler"] == "realesrgan"
        yield {"event": "done", "image": base64.b64encode(png(64, 64)).decode()}

    monkeypatch.setattr(images.diffusion, "events", events)
    response = api.post("/images/upscale", files={"file": ("source.png", png(), "image/png")})
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert response.content == png(64, 64)


@pytest.mark.asyncio
async def test_explicit_diffusers_selection_on_apple_does_not_migrate_to_mlx(monkeypatch):
    from unittest.mock import AsyncMock
    from app.services.images import generation as image_gen

    monkeypatch.setattr(image_gen.settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(
        type(image_gen.settings), "resolve_model", lambda self, role: apple_image.MODEL
    )
    generate = AsyncMock(return_value={"image": b"png"})
    monkeypatch.setattr(diffusion, "generate", generate)
    with pytest.raises(RuntimeError, match="Enable Diffusers"):
        await image_gen.generate(
            "mug",
            model="diffusers:stabilityai/sd-turbo",
            providers_cfg={
                "diffusers": {"enabled": False},
                "mflux": {"enabled": True, "timeout_s": 300},
            },
        )
    generate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("upscaler", ["none", "realesrgan"])
async def test_direct_generation_honors_selected_enhancement(local, monkeypatch, upscaler):
    calls = []

    async def stage(runtime, payload, timeout):
        calls.append(payload["operation"])
        if payload["operation"] == "encode":
            Path(payload["embedding"]).write_bytes(b"embedding")
        elif payload["operation"] == "generate":
            assert payload["width"] == 768 and payload["height"] == 1024 and payload["steps"] == 12
            Path(payload["output"]).write_bytes(png(768, 1024))
        else:
            assert payload["upscaler"] == "realesrgan"
            Path(payload["output"]).write_bytes(png(3072, 4096))
        yield {"event": "progress"}

    monkeypatch.setattr(apple_image, "_stage", stage)
    events = [
        event
        async for event in apple_image.local_events(
            "generate",
            apple_image.MODEL,
            prompt="landscape",
            profile="apple_medium",
            options={"width": 768, "height": 1024, "steps": 12, "upscaler": upscaler},
        )
    ]
    assert calls == (
        ["encode", "generate"] if upscaler == "none" else ["encode", "generate", "upscale"]
    )
    assert events[-1]["upscaler"] == upscaler
    assert events[-1]["height"] == (1024 if upscaler == "none" else 4096)


@pytest.mark.asyncio
async def test_img2img_source_reaches_mlx_after_encoder_and_is_cleaned(local, monkeypatch):
    calls = []
    source_paths = []

    async def stage(runtime, payload, timeout):
        calls.append(runtime)
        if runtime == "mlx":
            source_paths.append(Path(payload["source"]))
            with Image.open(payload["source"]) as image:
                assert image.size == (256, 256)
            assert payload["strength"] == 0.6
            Path(payload["output"]).write_bytes(png(256, 256))
        yield {"event": "progress"}

    monkeypatch.setattr(apple_image, "_stage", stage)
    events = [
        event
        async for event in apple_image.local_events(
            "generate",
            apple_image.MODEL,
            prompt="a red house",
            profile="apple_medium",
            image=base64.b64encode(png()).decode(),
            strength=0.6,
            options={"width": 256, "height": 256, "steps": 4, "upscaler": "none"},
        )
    ]
    assert events[-1]["event"] == "done"
    assert calls == ["encoder", "mlx"]
    assert source_paths and not source_paths[0].exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("full", [False, True])
async def test_inpainting_blends_after_mlx_before_upscale(local, monkeypatch, full):
    calls = []
    mask_stream = io.BytesIO()
    selection = Image.new("L", (256, 256), 255)
    if not full:
        selection.putpixel((0, 0), 0)
    selection.save(mask_stream, "PNG")

    async def stage(runtime, payload, timeout):
        calls.append((runtime, payload["operation"]))
        if payload["operation"] == "generate":
            Path(payload["output"]).write_bytes(png(256, 256))
        elif payload["operation"] == "segment_inpaint":
            Path(payload["output"]).write_bytes(png(256, 256))
        elif payload["operation"] == "blend_inpaint":
            assert Path(payload["input"]).exists()
            assert Path(payload["source"]).exists() and Path(payload["mask"]).exists()
            Path(payload["output"]).write_bytes(png(256, 256))
        yield {"event": "progress"}

    monkeypatch.setattr(apple_image, "_stage", stage)
    events = [
        event
        async for event in apple_image.local_events(
            "generate",
            apple_image.MODEL,
            image=base64.b64encode(png(256, 256)).decode(),
            mask=base64.b64encode(mask_stream.getvalue()).decode(),
            prompt="a red mug",
            profile="apple_medium",
            strength=1,
            options={"width": 256, "height": 256, "steps": 8, "upscaler": "none"},
        )
    ]
    expected = [("encoder", "encode"), ("mlx", "generate")]
    if not full:
        expected += [("mlx", "segment_inpaint"), ("blend", "blend_inpaint")]
    assert calls == expected
    assert events[-1]["event"] == "done"


def test_failed_encoder_conversion_removes_managed_full_precision_shards(tmp_path, monkeypatch):
    from app.services.images import apple_image_worker as worker
    import huggingface_hub

    cached = tmp_path / "hub"
    cached.mkdir()

    def download(repo, name, **kwargs):
        path = cached / Path(name).name
        path.write_bytes(b"cached source")
        return str(path)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    monkeypatch.setattr(worker, "encoder_ready", lambda path: False)
    monkeypatch.setattr(worker, "emit", lambda *args, **kwargs: None)

    def fail(*args):
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(worker, "quantize_worker", fail)
    root = tmp_path / "models"
    root.mkdir()
    with pytest.raises(RuntimeError, match="conversion failed"):
        worker.prepare_encoder(root)
    assert not list((root / "base/text_encoder").iterdir())
    assert not list(root.glob(".encoder-*"))
    assert len(list(cached.iterdir())) == 4  # Shared cache is untouched.


def test_obsolete_manifest_entries_do_not_poison_active_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(apple_image, "root", lambda: tmp_path)
    monkeypatch.setattr(apple_image, "runtime_ready", lambda stage: True)
    assets = apple_image.assets()
    assets.mkdir()
    files = {
        "inpaint/adapter": 1,
        "segmenter/model.safetensors": 1,
        "transformer-mlx-q8/weights": 1,
    }
    for name in files:
        path = assets / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x")
    files["transformer-mlx-q8.old-123/removed-weights"] = 123
    (assets / "installed.json").write_text(
        json.dumps({"version": 1, "revision": apple_image.REVISION, "files": files})
    )
    assert apple_image.installed()
    (assets / "transformer-mlx-q8/weights").unlink()
    assert not apple_image.installed()

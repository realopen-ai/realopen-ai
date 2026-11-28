"""Direct generation controls, durable sources and failure-safe publication."""

import base64
import io
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.dialects import postgresql

from app.api import images
from app.config import settings
from app.db.models import ImageGeneration, LensImage
from app.services import diffusion, image_studio
from app.services.apple_image import MODEL


def png(size=16):
    output = io.BytesIO()
    Image.new("RGB", (size, size), "red").save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(type(settings), "get_data_dir", lambda self: tmp_path)
    monkeypatch.setattr(settings, "HARDWARE_PROFILE", "apple_medium")
    monkeypatch.setattr(type(settings), "is_module_enabled", lambda self, name: True)
    monkeypatch.setattr(diffusion, "is_installed", AsyncMock(return_value=True))
    from app.services import model_prefs

    monkeypatch.setattr(model_prefs, "resolve_task_model", AsyncMock(return_value=None))

    class DB:
        def __init__(self):
            self.rows = []
            self.fail = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def add(self, row):
            self.rows.append(row)

        async def flush(self):
            for row in self.rows:
                if isinstance(row, ImageGeneration) and row.created_at is None:
                    row.created_at = datetime.now(timezone.utc)

        async def commit(self):
            if self.fail:
                raise RuntimeError("database failed")

        async def get(self, model, ident):
            return next(
                (row for row in self.rows if isinstance(row, model) and row.id == ident), None
            )

    db = DB()
    monkeypatch.setattr(image_studio, "async_session_factory", lambda: db)
    app = FastAPI()
    app.include_router(images.router)

    async def get_db():
        yield db

    app.dependency_overrides[images.get_db] = get_db
    return tmp_path, db, TestClient(app)


def body():
    return {
        "model": MODEL,
        "prompt": "a red mug",
        "seed": 42,
        "options": {"width": 768, "height": 768, "steps": 9, "upscaler": "span"},
    }


@pytest.mark.parametrize(
    "options",
    [
        {"width": 776},
        {"width": 1024, "height": 1024},
        {"steps": 0},
        {"steps": True},
        {"width": -16},
        {"upscaler": "unknown"},
        {"url": "https://example.com/model"},
    ],
)
def test_invalid_overrides_cannot_start_worker(setup, monkeypatch, options):
    generate = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", generate)
    request = body()
    request["options"].update(options)
    response = setup[2].post("/images/generate", json=request)
    assert response.status_code == 422
    generate.assert_not_awaited()


def test_direct_generation_saves_files_and_independent_lens_source(setup, monkeypatch):
    path, db, api = setup

    async def generate(*args, **kwargs):
        kwargs["on_progress"](
            {"event": "progress", "stage": "Generating image", "completed": 1, "total": 9}
        )
        return {
            "image": png(64),
            "original_data": base64.b64encode(png(16)).decode(),
            "width": 64,
            "height": 64,
            "seed": 42,
        }

    mock = AsyncMock(side_effect=generate)
    monkeypatch.setattr(images.image_gen, "generate", mock)
    response = api.post("/images/generate", json=body())
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["event"] == "completed"
    value = events[-1]["generation"]
    ident = UUID(value["id"])
    assert value["seed"] == 42 and value["parameters"]["width"] == 768
    assert "original_data" not in response.text
    assert image_studio.read_image(ident, "original") == png(16)
    assert image_studio.read_image(ident, "enhanced") == png(64)
    lens = next(row for row in db.rows if isinstance(row, LensImage))
    assert lens.generation_id == ident and lens.message_id is None and lens.document_id is None
    assert api.get(f"/images/generations/{ident}/image?variant=original").content == png(16)
    assert mock.await_args.kwargs["options"]["upscaler"] == "span"


@pytest.mark.asyncio
async def test_database_failure_does_not_leave_completed_files(setup):
    path, db, _ = setup
    db.fail = True
    with pytest.raises(RuntimeError, match="database failed"):
        await image_studio.save(
            "mug",
            MODEL,
            body()["options"],
            {"image": png(), "seed": 42, "width": 16, "height": 16},
            1,
        )
    assert not list((path / "image-generations").iterdir())


def test_failed_worker_never_publishes_history(setup, monkeypatch):
    path, db, api = setup
    monkeypatch.setattr(
        images.image_gen, "generate", AsyncMock(side_effect=RuntimeError("Not enough memory"))
    )
    events = [
        json.loads(line) for line in api.post("/images/generate", json=body()).text.splitlines()
    ]
    assert events[-1] == {"event": "error", "message": "Not enough memory"}
    assert not db.rows


def test_lens_sources_include_direct_generations_without_chats():
    from app.services.lens.search import gallery_rows

    sql = str(
        gallery_rows(source_types=["generated_images"]).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "image_generations" in sql and "generation_id" in sql
    assert "lens_images.generation_id IS NOT NULL" in sql


def test_capabilities_follow_profile_and_original_only_is_supported(monkeypatch):
    monkeypatch.setattr(settings, "HARDWARE_PROFILE", "apple_medium")
    assert (
        diffusion.generation_options(MODEL, {"width": 768, "height": 1024, "upscaler": "none"})[
            "upscaler"
        ]
        == "none"
    )
    assert diffusion.capabilities(MODEL)["max_pixels"] == 768 * 1024
    assert diffusion.capabilities(MODEL, "apple_large")["max_pixels"] == 1024 * 1024
    with pytest.raises(ValueError, match="enhancement"):
        diffusion.generation_options(
            "diffusers:stabilityai/sd-turbo", {"upscaler": "span"}, "nvidia_small"
        )


def test_img2img_source_survives_save_reload_and_rerun(setup, monkeypatch):
    _, _, api = setup
    worker = AsyncMock(return_value={"image": png(64), "width": 64, "height": 64, "seed": 42})
    monkeypatch.setattr(images.image_gen, "generate", worker)
    request = {**body(), "source_image": base64.b64encode(png(16)).decode(), "strength": 0.6}
    response = api.post("/images/generate", json=request)
    assert response.status_code == 200
    saved = json.loads(response.text.splitlines()[-1])["generation"]
    assert saved["parameters"]["mode"] == "img2img"
    assert saved["parameters"]["strength"] == 0.6
    source = api.get(saved["source_url"].removeprefix("/api")).content
    with Image.open(io.BytesIO(source)) as picture:
        assert picture.size == (16, 16)
    assert base64.b64decode(worker.await_args.kwargs["image"]) == source
    assert worker.await_args.kwargs["strength"] == 0.6
    assert "mode" not in worker.await_args.kwargs["options"]
    again = api.post(
        "/images/generate",
        json={
            **body(),
            "source_generation_id": saved["id"],
            "source_variant": "source",
            "strength": 0.6,
        },
    )
    assert json.loads(again.text.splitlines()[-1])["event"] == "completed"
    assert base64.b64decode(worker.await_args.kwargs["image"]) == source


@pytest.mark.parametrize(
    "extra",
    [
        {"source_image": "bad!"},
        {"source_image": "bad!", "strength": 0},
        {"source_image": "bad!", "strength": True},
        {"source_generation_id": "00000000-0000-0000-0000-000000000000"},
        {"source_image": "bad!", "source_generation_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_invalid_img2img_never_starts_generation(setup, monkeypatch, extra):
    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    assert setup[2].post("/images/generate", json={**body(), **extra}).status_code in {404, 422}
    worker.assert_not_awaited()


def test_inpainting_retains_source_and_mask_for_reruns(setup, monkeypatch):
    _, _, api = setup
    worker = AsyncMock(return_value={"image": png(16), "seed": 42, "width": 16, "height": 16})
    monkeypatch.setattr(images.image_gen, "generate", worker)
    mask_file = io.BytesIO()
    Image.new("L", (16, 16), 255).save(mask_file, "PNG")
    encoded_mask = base64.b64encode(mask_file.getvalue()).decode()
    response = api.post(
        "/images/generate",
        json={
            **body(),
            "source_image": base64.b64encode(png(16)).decode(),
            "mask_image": encoded_mask,
            "strength": 0.85,
        },
    )
    assert response.status_code == 200
    saved = json.loads(response.text.splitlines()[-1])["generation"]
    assert saved["parameters"]["mode"] == "inpaint"
    assert saved["source_url"] and saved["mask_url"]
    assert api.get(saved["mask_url"].removeprefix("/api")).content == mask_file.getvalue()
    assert worker.await_args.kwargs["mask"] == encoded_mask
    rerun = api.post(
        "/images/generate",
        json={
            **body(),
            "source_generation_id": saved["id"],
            "source_variant": "source",
            "mask_generation_id": saved["id"],
            "strength": 0.85,
        },
    )
    assert rerun.status_code == 200
    assert json.loads(rerun.text.splitlines()[-1])["generation"]["parameters"]["mode"] == "inpaint"
    assert worker.await_args.kwargs["mask"] == encoded_mask


@pytest.mark.parametrize("mask", ["bad!", base64.b64encode(png(4)).decode()])
def test_invalid_inpainting_never_starts_worker(setup, monkeypatch, mask):
    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    for payload in (
        {"mask_image": mask},
        {"source_image": base64.b64encode(png(16)).decode(), "mask_image": mask},
    ):
        assert setup[2].post("/images/generate", json={**body(), **payload}).status_code == 422
    worker.assert_not_awaited()


@pytest.mark.parametrize("inpaint,expected", [(True, 1.0), (False, 0.6)])
def test_default_strength_is_full_for_masked_replacement_only(
    setup, monkeypatch, inpaint, expected
):
    worker = AsyncMock(return_value={"image": png(16), "seed": 42, "width": 16, "height": 16})
    monkeypatch.setattr(images.image_gen, "generate", worker)
    request = {**body(), "source_image": base64.b64encode(png(16)).decode()}
    if inpaint:
        stream = io.BytesIO()
        Image.new("L", (16, 16), 255).save(stream, "PNG")
        request["mask_image"] = base64.b64encode(stream.getvalue()).decode()
    response = setup[2].post("/images/generate", json=request)
    assert response.status_code == 200
    assert worker.await_args.kwargs["strength"] == expected
    saved = json.loads(response.text.splitlines()[-1])["generation"]
    assert saved["parameters"]["strength"] == expected

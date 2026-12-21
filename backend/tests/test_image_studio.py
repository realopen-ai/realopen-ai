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
from app.services.images import diffusion, studio as image_studio, input as image_input
from app.services.images.apple_image import MODEL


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
    from app.services.inference import model_prefs
    from app.services.images import ollama_image

    monkeypatch.setattr(ollama_image, "models", AsyncMock(return_value=[]))

    monkeypatch.setattr(model_prefs, "resolve_task_model", AsyncMock(return_value=None))

    class DB:
        def __init__(self):
            self.rows = []
            self.fail = False
            self.exit_fail = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            if self.exit_fail:
                raise RuntimeError("session exit failed after commit")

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
async def test_ambiguous_commit_failure_retains_files_for_reconciliation(setup):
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
    assert len(list((path / "image-generations").iterdir())) == 1


def test_failed_worker_never_publishes_history(setup, monkeypatch):
    path, db, api = setup
    monkeypatch.setattr(
        images.image_gen, "generate", AsyncMock(side_effect=RuntimeError("Not enough memory"))
    )
    events = [
        json.loads(line) for line in api.post("/images/generate", json=body()).text.splitlines()
    ]
    assert events[-1] == {"event": "error", "message": "Image generation failed. Please try again."}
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
        assert picture.size == (768, 768)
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
    expected_mask = image_input.prepare_mask(encoded_mask, png(16), (768, 768))
    assert api.get(saved["mask_url"].removeprefix("/api")).content == expected_mask
    expected_encoded = base64.b64encode(expected_mask).decode()
    assert worker.await_args.kwargs["mask"] == expected_encoded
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
    assert worker.await_args.kwargs["mask"] == expected_encoded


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


@pytest.mark.asyncio
async def test_error_after_commit_keeps_published_files(setup):
    path, db, _ = setup
    db.exit_fail = True
    with pytest.raises(RuntimeError, match="after commit"):
        await image_studio.save(
            "mug",
            MODEL,
            body()["options"],
            {"image": png(), "seed": 42, "width": 16, "height": 16},
            1,
        )
    row = next(row for row in db.rows if isinstance(row, ImageGeneration))
    assert image_studio.read_image(row.id, "original") == png()


@pytest.mark.asyncio
async def test_cancellation_during_commit_waits_and_retains_files(setup):
    import asyncio

    path, db, _ = setup
    entered, release = asyncio.Event(), asyncio.Event()

    async def commit():
        entered.set()
        await release.wait()

    db.commit = commit
    task = asyncio.create_task(
        image_studio.save(
            "mug",
            MODEL,
            body()["options"],
            {"image": png(), "seed": 42, "width": 16, "height": 16},
            1,
        )
    )
    await entered.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    row = next(row for row in db.rows if isinstance(row, ImageGeneration))
    assert image_studio.read_image(row.id, "original") == png()


def test_disabled_provider_is_rejected_before_streaming(setup, monkeypatch):
    monkeypatch.setattr(
        images.image_gen, "_providers_config", lambda: {"mflux": {"enabled": False}}
    )
    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    assert setup[2].post("/images/generate", json=body()).status_code == 409
    worker.assert_not_awaited()


def test_image_request_limit_checks_declared_and_chunked_bodies(setup, monkeypatch):
    from app.core import request_limits as image_request_limits

    monkeypatch.setattr(image_request_limits, "MAX_IMAGE_BODY", 32)
    assert (
        setup[2]
        .post("/images/generate", content=b"{}", headers={"content-length": "33"})
        .status_code
        == 413
    )
    assert (
        setup[2].post("/images/generate", content=iter([b"x" * 20, b"y" * 20])).status_code == 413
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [False, True])
async def test_generation_deletion_removes_files_only_after_successful_commit(setup, failed):
    from uuid import uuid4

    path, db, _ = setup
    ident = uuid4()
    folder = image_studio.directory(ident)
    folder.mkdir(parents=True)
    (folder / "original.png").write_bytes(png())
    db.execute = AsyncMock()
    commits = []

    async def commit():
        commits.append(folder.exists())
        if failed:
            raise RuntimeError("ambiguous delete")

    db.commit = commit
    if failed:
        with pytest.raises(RuntimeError, match="ambiguous"):
            await image_studio.delete(ident)
        assert folder.is_dir()
    else:
        await image_studio.delete(ident)
        assert not folder.exists()
        await image_studio.delete(ident)  # Idempotent cleanup retries.
        assert commits == [True, False]


def test_progress_flood_is_coalesced_but_saved_result_is_delivered(setup, monkeypatch):
    async def generate(*args, **kwargs):
        for i in range(10000):
            kwargs["on_progress"]({"event": "progress", "completed": i, "total": 10000})
        return {"image": png(), "width": 16, "height": 16, "seed": 42}

    monkeypatch.setattr(images.image_gen, "generate", generate)
    events = [
        json.loads(line)
        for line in setup[2].post("/images/generate", json=body()).text.splitlines()
    ]
    progress = [event for event in events if event["event"] == "progress"]
    assert 0 < len(progress) <= 4
    assert progress[-1]["completed"] == 9999
    assert events[-1]["event"] == "completed"


@pytest.mark.asyncio
async def test_precommit_failure_cleans_unpublished_files(setup):
    path, db, _ = setup
    db.flush = AsyncMock(side_effect=RuntimeError("flush failed"))
    with pytest.raises(RuntimeError, match="flush failed"):
        await image_studio.save(
            "mug",
            MODEL,
            body()["options"],
            {"image": png(), "seed": 42, "width": 16, "height": 16},
            1,
        )
    assert not list((path / "image-generations").iterdir())


def test_studio_routes_selected_ollama_model_and_persists_backend(setup, monkeypatch):
    from app.services.images import ollama_image

    monkeypatch.setattr(
        ollama_image,
        "models",
        AsyncMock(return_value=[{"id": "x/flux2-klein:4b", "available": True, "installed": True}]),
    )
    ollama = AsyncMock(
        return_value={
            "image": png(512),
            "width": 512,
            "height": 512,
            "seed": 42,
            "provider": "Ollama",
            "model_digest": "sha256:installed-model",
        }
    )
    monkeypatch.setattr(ollama_image, "generate", ollama)
    managed = AsyncMock()
    monkeypatch.setattr(diffusion, "generate", managed)
    request = {
        **body(),
        "model": "x/flux2-klein:4b",
        "options": {"width": 512, "height": 512, "steps": 4, "upscaler": "none"},
    }
    response = setup[2].post("/images/generate", json=request)
    assert response.status_code == 200
    saved = json.loads(response.text.splitlines()[-1])["generation"]
    assert saved["model"] == "x/flux2-klein:4b"
    assert saved["parameters"]["backend"] == "ollama"
    assert saved["parameters"]["model_digest"] == "sha256:installed-model"
    assert ollama.await_args.args[1] == "x/flux2-klein:4b"
    managed.assert_not_awaited()


def test_numbered_references_persist_in_order_and_rerun_without_uploads(setup, monkeypatch):
    from app.services.images.klein_image import MODEL as KLEIN

    _, db, api = setup
    worker = AsyncMock(return_value={"image": png(64), "width": 64, "height": 64, "seed": 42})
    monkeypatch.setattr(images.image_gen, "generate", worker)
    references = []
    for color in ("red", "green", "blue"):
        buffer = io.BytesIO()
        Image.new("RGB", (640, 320), color).save(buffer, "PNG")
        references.append({"image": base64.b64encode(buffer.getvalue()).decode()})
    request = {**body(), "model": KLEIN, "references": references}
    response = api.post("/images/generate", json=request)
    assert response.status_code == 200
    saved = json.loads(response.text.splitlines()[-1])["generation"]
    assert saved["parameters"]["mode"] == "references"
    assert saved["parameters"]["reference_count"] == 3
    assert saved["source_url"] is None and saved["mask_url"] is None
    assert len(saved["reference_urls"]) == 3
    originals = []
    for index, url in enumerate(saved["reference_urls"]):
        data = api.get(url.removeprefix("/api")).content
        originals.append(data)
        with Image.open(io.BytesIO(data)) as image:
            assert image.size == (512, 256)
            assert image.getpixel((0, 0)) == [(255, 0, 0), (0, 128, 0), (0, 0, 255)][index]
    assert [
        base64.b64decode(value) for value in worker.await_args.kwargs["references"]
    ] == originals
    assert (
        api.get(f"/images/generations/{saved['id']}").json()["reference_urls"]
        == saved["reference_urls"]
    )
    # Reorder saved references explicitly; the stored sources remain independent.
    again = api.post(
        "/images/generate",
        json={
            **request,
            "references": [{"generation_id": saved["id"], "reference_index": i} for i in (3, 1, 2)],
        },
    )
    assert json.loads(again.text.splitlines()[-1])["event"] == "completed"
    assert [base64.b64decode(value) for value in worker.await_args.kwargs["references"]] == [
        originals[i] for i in (2, 0, 1)
    ]


@pytest.mark.parametrize(
    "references",
    [
        [],
        [{}],
        [{"image": "bad"}],
        [{"image": "bad", "generation_id": "00000000-0000-0000-0000-000000000000"}],
        [{"image": "bad", "reference_index": 1}],
        [{"image": "bad"}] * 4,
        [{"generation_id": "00000000-0000-0000-0000-000000000000", "reference_index": 4}],
    ],
)
def test_invalid_references_never_start_worker(setup, monkeypatch, references):
    from app.services.images.klein_image import MODEL as KLEIN

    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    assert (
        setup[2]
        .post("/images/generate", json={**body(), "model": KLEIN, "references": references})
        .status_code
        == 422
    )
    worker.assert_not_awaited()


def test_reference_modes_are_capability_gated(setup, monkeypatch):
    from app.services.images.klein_image import MODEL as KLEIN

    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    encoded = base64.b64encode(png()).decode()
    api = setup[2]
    for request in (
        {**body(), "references": [{"image": encoded}]},
        {**body(), "model": KLEIN, "source_image": encoded},
        {**body(), "model": KLEIN, "source_image": encoded, "references": [{"image": encoded}]},
    ):
        assert api.post("/images/generate", json=request).status_code == 422
    worker.assert_not_awaited()


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError, OSError])
def test_preparation_errors_keep_internal_details_in_logs(setup, monkeypatch, caplog, error_type):
    from app.services.images.klein_image import MODEL as KLEIN

    secret = "/private/models/checkpoint: secret-access-token"

    async def events(*args, **kwargs):
        yield {"event": "status", "message": "Preparing model"}
        raise error_type(secret)

    monkeypatch.setattr(diffusion, "events", events)
    monkeypatch.setattr(images.image_gen, "_providers_config", lambda: {})
    response = setup[2].post("/images/prepare", json={"model": KLEIN})
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[0]["event"] == "status"
    assert events[-1] == {
        "event": "error",
        "message": "Model preparation failed. Please try again.",
    }
    assert secret not in response.text
    assert secret in caplog.text
    assert any(record.exc_info for record in caplog.records)


def test_generation_errors_do_not_expose_worker_details(setup, monkeypatch, caplog):
    secret = "/private/models/checkpoint: secret-access-token"
    worker = AsyncMock(side_effect=RuntimeError(secret))
    monkeypatch.setattr(images.image_gen, "generate", worker)
    response = setup[2].post("/images/generate", json=body())
    assert secret not in response.text
    assert json.loads(response.text.splitlines()[-1]) == {
        "event": "error",
        "message": "Image generation failed. Please try again.",
    }
    assert secret in caplog.text
    assert not setup[1].rows


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError, OSError])
def test_upscale_errors_do_not_expose_worker_details(setup, monkeypatch, caplog, error_type):
    secret = "/private/models/checkpoint: secret-access-token"

    async def events(*args, **kwargs):
        yield {"event": "status", "message": "Enhancing image"}
        raise error_type(secret)

    monkeypatch.setattr(diffusion, "events", events)
    monkeypatch.setattr(images.image_gen, "_providers_config", lambda: {})
    response = setup[2].post("/images/upscale", files={"file": ("source.png", png(), "image/png")})
    assert response.status_code == 503
    assert response.json()["detail"] == "Image enhancement failed. Please try again."
    assert secret not in response.text
    assert secret in caplog.text

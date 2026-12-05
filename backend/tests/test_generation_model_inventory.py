"""Brain inventory reuses Studio readiness and single-model installers."""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import model_manager as api, modules
from app.services.images import diffusion, generation as image_gen
from app.services.video import runtime as video_runtime
from app.services.images.klein_image import MODEL as KLEIN
from app.services.model_manager import generation_models as managed
from app.services.video.inference.catalog import MODEL, DISTILLED


@pytest.fixture
def snapshot(monkeypatch):
    monkeypatch.setattr(managed.settings, "HARDWARE_PROFILE", "apple_large")
    monkeypatch.setattr(type(managed.settings), "is_module_enabled", lambda *args: True)
    image = {"id": KLEIN, "title": "Klein", "backend": "mlx", "installed": True, "available": True}
    monkeypatch.setattr(
        image_gen,
        "catalogue",
        AsyncMock(
            return_value=[
                image,
                {"id": "ollama-image", "title": "Ollama", "backend": "ollama", "installed": True},
            ]
        ),
    )
    monkeypatch.setattr(
        video_runtime,
        "status",
        AsyncMock(
            return_value={
                "models": [
                    {
                        "id": MODEL,
                        "installed": True,
                        "eligible": True,
                        "precision": "Q8",
                        "evidence": "local",
                    },
                    {
                        "id": DISTILLED,
                        "installed": False,
                        "eligible": False,
                        "reason": "Requires more memory",
                        "evidence": "public",
                    },
                ]
            }
        ),
    )


@pytest.mark.asyncio
async def test_managed_inventory_reuses_readiness_and_deduplicates_ollama(snapshot):
    image, video = (await managed.inventory())["groups"]
    assert image["kind"] == "image" and video["kind"] == "video"
    klein = next(row for row in image["models"] if row["id"] == KLEIN)
    assert klein["installed"] and klein["available"] and not klein["can_install"]
    assert all(row["backend"] != "ollama" for row in image["models"])
    assert video["models"][0]["default"] and video["models"][0]["available"]
    optional = video["models"][1]
    assert not optional["can_install"] and optional["reason"] == "Requires more memory"
    assert optional["evidence"] == "public"


@pytest.mark.asyncio
async def test_model_disabled_does_not_hide_installed_weights(snapshot, monkeypatch):
    monkeypatch.setattr(type(managed.settings), "is_module_enabled", lambda *args: False)
    image, video = (await managed.inventory())["groups"]
    assert not image["enabled"] and not video["enabled"]
    assert video["models"][0]["installed"] and not video["models"][0]["available"]


@pytest.mark.asyncio
async def test_unreachable_video_runtime_preserves_profile_catalogue(snapshot, monkeypatch):
    monkeypatch.setattr(video_runtime, "status", AsyncMock(return_value={"models": []}))
    image, video = (await managed.inventory())["groups"]
    assert image["models"] and video["error"]
    assert [row["id"] for row in video["models"]] == [MODEL, DISTILLED]
    assert all(not row["can_install"] and not row["available"] for row in video["models"])


@pytest.mark.asyncio
async def test_partial_failure_keeps_other_models_and_hides_transport_details(
    snapshot, monkeypatch
):
    monkeypatch.setattr(
        image_gen,
        "catalogue",
        AsyncMock(side_effect=RuntimeError("https://private.example/?secret=token")),
    )
    result = await managed.inventory()
    assert result["groups"][0]["models"] and result["groups"][0]["error"]
    assert result["groups"][1]["models"][0]["installed"]
    assert "private.example" not in json.dumps(result)
    assert all(not row["can_install"] for row in result["groups"][0]["models"])


@pytest.mark.asyncio
async def test_unsupported_profile_returns_empty_groups(snapshot, monkeypatch):
    monkeypatch.setattr(managed.settings, "HARDWARE_PROFILE", "cpu_small")
    monkeypatch.setattr(image_gen, "catalogue", AsyncMock(return_value=[]))
    assert all(not group["models"] for group in (await managed.inventory())["groups"])


def test_inventory_route_does_not_require_generic_model_host(snapshot, monkeypatch):
    host = AsyncMock(side_effect=AssertionError("Generic host should not be called"))
    monkeypatch.setattr(api, "host_call", host)
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    with TestClient(app) as client:
        response = client.get("/api/model-manager/generation")
    assert response.status_code == 200 and len(response.json()["groups"]) == 2
    host.assert_not_awaited()


@pytest.mark.parametrize("failed", [False, True])
def test_selected_image_installer_reuses_worker_and_reports_failure(snapshot, monkeypatch, failed):
    calls = []

    async def events(operation, model, **kwargs):
        calls.append((operation, model, kwargs))
        yield {"event": "status", "message": "Checking cached weights"}
        if failed:
            yield {"event": "error", "message": "failed"}

    monkeypatch.setattr(diffusion, "events", events)
    app = FastAPI()
    app.include_router(modules.router, prefix="/api")
    with TestClient(app) as client:
        response = client.post(
            "/api/modules/install", json={"module": "image_generation", "model": KLEIN}
        )
        assert response.status_code == 200
        assert calls == [("install", KLEIN, {"profile": "apple_large"})]
        assert '"event": "pull_status"' in response.text
        assert ('"event": "pull_done"' in response.text) == (not failed)
        assert ('"event": "pull_error"' in response.text) == failed
        assert ('"event": "install_complete"' in response.text) == (not failed)
        assert (
            client.post(
                "/api/modules/install",
                json={"module": "image_generation", "model": "mflux:../../private"},
            ).status_code
            == 422
        )
    assert len(calls) == 1

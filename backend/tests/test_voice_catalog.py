import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import voice
from app.services.voice import catalog as voice_catalog


@pytest.fixture
def storage(tmp_path, monkeypatch):
    root = tmp_path / "voices"
    root.mkdir()
    monkeypatch.setattr(voice_catalog, "custom_root", lambda: root)
    monkeypatch.setattr(voice_catalog, "repo_cache_dir", lambda repo: tmp_path / "hub")
    (root / "my-voice.json").write_text(
        json.dumps({"id": "my-voice", "name": "Original name", "voice": "custom:my-voice"})
    )
    (root / "my-voice.wav").write_bytes(b"original sample")
    (root / "my-voice.safetensors").write_bytes(b"original embedding")
    return root


def test_rename_preserves_stable_identity_and_embedding(storage):
    result = voice_catalog.rename("my-voice", "  My   narrator  ")
    assert result == {"id": "my-voice", "voice": "custom:my-voice", "name": "My narrator"}
    assert (storage / "my-voice.safetensors").read_bytes() == b"original embedding"
    assert voice_catalog.custom_voices() == [result]
    assert not list(storage.glob(".voice-*"))


def test_delete_removes_custom_assets_only(storage):
    elsewhere = storage.parent / "saved-recording.wav"
    elsewhere.write_bytes(b"keep")
    voice_catalog.delete("my-voice")
    assert not list(storage.iterdir())
    assert elsewhere.read_bytes() == b"keep"


@pytest.mark.parametrize("ident", ["..", "../outside", "voice/other", "bad\\name", ""])
def test_path_traversal_is_rejected(storage, ident):
    with pytest.raises(ValueError):
        voice_catalog.delete(ident)
    with pytest.raises(ValueError):
        voice_catalog.rename(ident, "New name")
    assert (storage / "my-voice.safetensors").exists()


def test_symlinks_and_empty_names_are_rejected(storage):
    target = storage.parent / "external.json"
    target.write_text("private")
    (storage / "link.json").symlink_to(target)
    with pytest.raises(ValueError):
        voice_catalog.delete("link")
    with pytest.raises(ValueError):
        voice_catalog.rename("my-voice", " ")
    assert target.read_text() == "private"


@pytest.mark.parametrize("suffix", ["/outside.json", "/../outside.json", ".json/../../outside", ""])
def test_custom_path_rejects_unexpected_suffixes(storage, suffix):
    with pytest.raises(ValueError):
        voice_catalog.custom_path("my-voice", suffix)


def test_custom_path_rejects_symlinks_within_voice_store(storage):
    (storage / "alias.json").symlink_to(storage / "my-voice.json")
    with pytest.raises(ValueError):
        voice_catalog.custom_path("alias", ".json")


def test_missing_custom_path_is_not_constructed(storage):
    with pytest.raises(FileNotFoundError):
        voice_catalog.custom_path("missing", ".json")


def test_delete_allows_missing_optional_assets(storage):
    (storage / "my-voice.wav").unlink()
    (storage / "my-voice.safetensors").unlink()
    voice_catalog.delete("my-voice")
    assert not list(storage.iterdir())


def test_readiness_uses_local_embedding_for_the_current_language(storage):
    embedding = (
        storage.parent
        / "hub/snapshots/revision/languages/english_2026-04/embeddings/anna.safetensors"
    )
    embedding.parent.mkdir(parents=True)
    embedding.write_bytes(b"cached")
    states = {entry["voice"]: entry["status"] for entry in voice_catalog.catalog("english_2026-04")}
    assert states["anna"] == states["custom:my-voice"] == "ready"
    assert states["alba"] == "needs_preparation"
    assert (
        next(item for item in voice_catalog.catalog("french") if item["voice"] == "anna")["status"]
        == "needs_preparation"
    )
    embedding.unlink()
    assert (
        next(item for item in voice_catalog.catalog("english_2026-04") if item["voice"] == "anna")[
            "status"
        ]
        == "needs_preparation"
    )


@pytest.fixture
def api(storage, monkeypatch):
    original = httpx.AsyncClient
    state = {"voice": "custom:my-voice", "speed": 1.0}
    calls = []
    failure = {"delete": False}

    def handler(request):
        calls.append(
            (
                request.method,
                request.url.path,
                json.loads(request.content) if request.content else None,
            )
        )
        if request.url.path == "/v1/voices/prepare":
            return httpx.Response(200, json={"ready": True})
        if request.method == "PATCH":
            return httpx.Response(
                200, json=voice_catalog.rename("my-voice", json.loads(request.content)["name"])
            )
        if request.method == "DELETE":
            if failure["delete"]:
                return httpx.Response(500, text="internal/private")
            voice_catalog.delete("my-voice")
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(
            200,
            json={
                "custom": voice_catalog.custom_voices(),
                "catalog": voice_catalog.catalog("english_2026-04"),
                "management_version": 1,
            },
        )

    def client(*args, **kwargs):
        return original(*args, **{**kwargs, "transport": httpx.MockTransport(handler)})

    monkeypatch.setattr(voice.httpx, "AsyncClient", client)
    monkeypatch.setattr(voice.settings, "VOICE_RUNTIME_URL", "http://native")
    monkeypatch.setattr(voice.settings, "VOICE_ENABLED", True)
    monkeypatch.setattr(voice.voice_settings, "get", lambda: dict(state))
    monkeypatch.setattr(voice.voice_settings, "update", lambda patch: state.update(patch))
    monkeypatch.setattr(
        voice,
        "get_voices",
        AsyncMock(
            return_value={
                "builtin": ["mary", "anna"],
                "custom": [{"id": "my-voice", "name": "My voice", "voice": "custom:my-voice"}],
            }
        ),
    )
    app = FastAPI()
    app.include_router(voice.router, prefix="/api")
    return TestClient(app), state, calls, failure


def test_shared_catalog_and_prepare_do_not_change_default_voice(api):
    client, state, calls, _ = api
    catalog = client.get("/api/voice/catalog")
    assert catalog.status_code == 200 and catalog.json()["management_available"]
    assert client.post("/api/voice/prepare", json={"voice": "anna"}).status_code == 200
    assert state["voice"] == "custom:my-voice"
    assert calls[-1] == ("POST", "/v1/voices/prepare", {"voice": "anna"})
    assert client.post("/api/voice/prepare", json={"voice": "unknown"}).status_code == 422


def test_settings_rename_and_default_deletion_use_same_voice_store(api, storage):
    client, state, _, _ = api
    assert (
        client.patch("/api/voice/voices/my-voice", json={"name": "Narrator"}).json()["name"]
        == "Narrator"
    )
    assert (storage / "my-voice.safetensors").exists()
    assert client.delete("/api/voice/voices/my-voice").status_code == 200
    assert state["voice"] == "mary"
    assert not (storage / "my-voice.json").exists()


def test_failed_deletion_restores_default_and_sanitizes_response(api):
    client, state, _, failure = api
    failure["delete"] = True
    response = client.delete("/api/voice/voices/my-voice")
    assert response.status_code == 502
    assert "internal/private" not in response.text
    assert state["voice"] == "custom:my-voice"


@pytest.fixture
def native_host(storage, monkeypatch):
    import importlib.util
    import sys
    from contextlib import nullcontext
    from pathlib import Path
    from types import SimpleNamespace
    from app.config import settings
    from app.services.dependencies import pip_persistence
    from app.voice import asr, tts
    from native import services

    monkeypatch.setattr(pip_persistence, "activate_persistent_site_packages", lambda: None)
    monkeypatch.setattr(
        services, "NativeSearchRuntime", lambda: SimpleNamespace(close=lambda: None)
    )
    monkeypatch.setattr(settings, "VOICE_RUNTIME_URL", settings.VOICE_RUNTIME_URL)
    monkeypatch.setattr(settings, "REALOPEN_RUNTIME", "native")
    monkeypatch.setattr(
        type(settings),
        "get_voice_config",
        lambda self: SimpleNamespace(
            asr=None, tts=SimpleNamespace(voice="mary", language="english_2026-04")
        ),
    )
    engine = SimpleNamespace(status=lambda: {})
    monkeypatch.setattr(asr, "create_asr_engine", lambda spec: engine)
    monkeypatch.setattr(tts, "create_tts_engine", lambda spec: engine)
    path = Path(__file__).resolve().parents[2] / "scripts/host-runtime-server.py"
    spec = importlib.util.spec_from_file_location("voice_management_host_test", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "online_hub", nullcontext)
    return TestClient(module.app), module


def test_native_catalog_rename_delete_and_engine_eviction(native_host, storage):
    client, module = native_host
    catalog = client.get("/v1/voices").json()
    assert catalog["management_version"] == 1
    assert any(row["voice"] == "custom:my-voice" for row in catalog["catalog"])
    assert (
        client.patch("/v1/voices/my-voice", json={"name": "Narrator"}).json()["name"] == "Narrator"
    )
    source = str(storage / "my-voice.safetensors")
    module._tts_for_voice("custom:my-voice")
    assert source in module.tts_engines
    assert client.delete("/v1/voices/my-voice").status_code == 200
    assert source not in module.tts_engines
    assert client.get("/v1/voices").json()["custom"] == []
    assert client.patch("/v1/voices/missing", json={"name": "New"}).status_code == 404
    assert client.patch("/v1/voices/bad%5Cname", json={"name": "New"}).status_code == 422


def test_preview_returns_wav_without_publishing_or_changing_preferences(api, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from app.voice import tts
    from app.services.media import studio_audio

    client, state, _, _ = api

    async def synthesize(text):
        assert "short preview" in text
        yield b"\x00\x00" * 2400

    engine = SimpleNamespace(synthesize=synthesize, cancel=AsyncMock())
    captured = []

    def create(spec):
        captured.append(spec.voice)
        return engine

    monkeypatch.setattr(tts, "create_tts_engine", create)
    monkeypatch.setattr(studio_audio, "root", lambda: tmp_path / "saved-clips")
    response = client.post("/api/voice/preview", json={"voice": "anna"})
    assert response.status_code == 200 and response.content.startswith(b"RIFF")
    assert captured == ["anna"]
    assert state["voice"] == "custom:my-voice"
    assert not studio_audio.root().exists()
    engine.cancel.assert_awaited_once()


def test_native_preparation_failure_is_actionable_and_does_not_expose_details(native_host):
    client, module = native_host
    engine = module.tts_engines["mary"]
    engine.warm_up = AsyncMock(side_effect=RuntimeError("private/token/cache/path"))
    response = client.post("/v1/voices/prepare", json={"voice": "mary"})
    assert response.status_code == 502
    assert "retry" in response.json()["detail"]
    assert "private/token" not in response.text
    assert client.post("/v1/voices/prepare", json={"voice": "unknown"}).status_code == 422


def test_preview_preparation_error_offers_retry_without_exposing_runtime_details(api, monkeypatch):
    from types import SimpleNamespace
    from app.voice import tts

    client, state, _, _ = api

    async def synthesize(text):
        raise tts.TtsError("private/account/token", code="tts_voice_preparation_failed")
        yield b""

    engine = SimpleNamespace(synthesize=synthesize, cancel=AsyncMock())
    monkeypatch.setattr(tts, "create_tts_engine", lambda spec: engine)
    response = client.post("/api/voice/preview", json={"voice": "anna"})
    assert response.status_code == 502
    assert "retry preparation" in response.json()["detail"]
    assert "private/account" not in response.text
    assert state["voice"] == "custom:my-voice"

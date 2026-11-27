"""Provider dispatch and migration tests. No model downloads or inference."""

from unittest.mock import AsyncMock
import pytest
from app.services import image_gen, diffusion

MODEL = "diffusers:stabilityai/sd-turbo"


@pytest.fixture
def generator(monkeypatch):
    monkeypatch.setattr(diffusion, "specification", lambda model: {"repo": model})
    monkeypatch.setattr(type(image_gen.settings), "resolve_model", lambda self, role: MODEL)
    generate = AsyncMock(return_value={"image": b"png", "provider": "Diffusers"})
    monkeypatch.setattr(diffusion, "generate", generate)
    return generate


@pytest.mark.asyncio
async def test_generation_forwards_model_seed_timeout_and_progress(generator):
    def progress(event):
        return None

    result = await image_gen.generate(
        "heart",
        MODEL,
        {"diffusers": {"enabled": True, "timeout_s": 120}},
        seed=42,
        on_progress=progress,
    )
    assert result["provider"] == "Diffusers"
    generator.assert_awaited_once_with("heart", MODEL, seed=42, on_progress=progress, timeout=120)


@pytest.mark.asyncio
@pytest.mark.parametrize("old_model", [None, "x/flux2-klein:4b", "sdxl:q4_k_m"])
async def test_old_overrides_migrate_to_current_profile(generator, old_model):
    await image_gen.generate("heart", model=old_model, providers_cfg={"ollama": {"enabled": True}})
    assert generator.await_args.args[1] == MODEL


@pytest.mark.asyncio
async def test_disabled_provider_does_not_generate(generator):
    with pytest.raises(RuntimeError, match="Enable Diffusers"):
        await image_gen.generate("heart", providers_cfg={"diffusers": {"enabled": False}})
    generator.assert_not_awaited()


@pytest.mark.asyncio
async def test_saved_provider_configuration_is_used(generator, monkeypatch):
    monkeypatch.setattr(image_gen, "_providers_config", lambda: {"diffusers": {"timeout_s": 90}})
    await image_gen.generate("heart")
    assert generator.await_args.kwargs["timeout"] == 90


@pytest.mark.asyncio
async def test_unavailable_model_fails_before_worker(monkeypatch, generator):
    def invalid(model):
        raise ValueError("Unsupported image model")

    monkeypatch.setattr(diffusion, "specification", invalid)
    with pytest.raises(ValueError, match="supported"):
        await image_gen.generate("heart", model=MODEL)
    generator.assert_not_awaited()


@pytest.mark.asyncio
async def test_memory_release_only_targets_initiating_chat_model(generator, monkeypatch):
    release = AsyncMock()
    monkeypatch.setattr(image_gen, "release_chat_memory", release)
    await image_gen.generate("heart", MODEL, chat_model="local-chat", providers_cfg={})
    release.assert_awaited_once_with("local-chat")
    release.reset_mock()
    await image_gen.generate(
        "heart",
        MODEL,
        chat_model="local-chat",
        providers_cfg={"diffusers": {"release_chat_model": False}},
    )
    release.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_image_preference_is_not_advertised_as_effective(monkeypatch):
    from app.services import model_prefs

    monkeypatch.setattr(model_prefs, "get_prefs", lambda: {"image": "x/flux2-klein:4b"})
    monkeypatch.setattr(diffusion, "specifications", lambda: {MODEL: {}})
    monkeypatch.setattr(type(model_prefs.settings), "resolve_model", lambda self, role: MODEL)
    valid = AsyncMock(return_value=True)
    monkeypatch.setattr(model_prefs, "_is_valid_model", valid)
    assert await model_prefs.resolve_task_model("image") == MODEL
    valid.assert_not_awaited()

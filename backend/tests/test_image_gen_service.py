"""Authoritative provider dispatch and default-selection tests. No model downloads or inference."""

from unittest.mock import AsyncMock
import pytest
from app.services.images import generation as image_gen, diffusion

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
@pytest.mark.parametrize("old_model", [None])
async def test_unset_model_uses_profile_default(generator, old_model):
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
async def test_saved_ollama_image_preference_is_authoritative(monkeypatch):
    from app.services.inference import model_prefs

    monkeypatch.setattr(model_prefs, "get_prefs", lambda: {"image": "x/flux2-klein:4b"})
    monkeypatch.setattr(diffusion, "specifications", lambda: {MODEL: {}})
    monkeypatch.setattr(type(model_prefs.settings), "resolve_model", lambda self, role: MODEL)
    valid = AsyncMock(return_value=True)
    monkeypatch.setattr(model_prefs, "_is_valid_model", valid)
    assert await model_prefs.resolve_task_model("image") == "x/flux2-klein:4b"
    valid.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["x/flux2-klein:4b", "ollama:x/flux2-klein:4b"])
async def test_ollama_selection_routes_to_ollama_without_substitution(
    generator, monkeypatch, model
):
    from app.services.images import ollama_image

    info = {"available": True}
    monkeypatch.setattr(ollama_image, "describe", AsyncMock(return_value=info))
    ollama = AsyncMock(return_value={"image": b"png", "provider": "Ollama", "model": model})
    monkeypatch.setattr(ollama_image, "generate", ollama)
    result = await image_gen.generate(
        "a red mug", model, providers_cfg={"ollama": {"timeout_s": 90}}
    )
    assert result["provider"] == "Ollama"
    assert ollama.await_args.args[1] == model and ollama.await_args.kwargs["timeout"] == 90
    generator.assert_not_awaited()


@pytest.mark.asyncio
async def test_unavailable_ollama_does_not_fall_back_or_release_chat(generator, monkeypatch):
    from app.services.images import ollama_image

    monkeypatch.setattr(
        ollama_image,
        "describe",
        AsyncMock(
            return_value={"available": False, "unavailable_reason": "Ollama runtime unavailable"}
        ),
    )
    release = AsyncMock()
    monkeypatch.setattr(image_gen, "release_chat_memory", release)
    with pytest.raises(RuntimeError, match="Ollama runtime unavailable"):
        await image_gen.generate("a mug", "x/flux2-klein:4b", chat_model="chat")
    generator.assert_not_awaited()
    release.assert_not_awaited()


@pytest.mark.asyncio
async def test_mlx_selection_keeps_its_model_and_provider_settings(generator):
    model = "mflux:example/model"
    await image_gen.generate("a mug", model, providers_cfg={"mflux": {"timeout_s": 321}})
    assert generator.await_args.args[1] == model
    assert generator.await_args.kwargs["timeout"] == 321

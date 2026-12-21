"""Authoritative image-model routing across Ollama, MLX and Diffusers."""

import asyncio
import httpx

from app.config import settings
from app.services.images import diffusion

DEFAULT_TIMEOUT_S = 600.0


def _providers_config():
    from app.agent.tools import config_store

    config = config_store.get_tool_config("use_image_gen") or {}
    return (config.get("custom") or {}).get("providers") or {}


async def release_chat_memory(model):
    from app.services.inference.providers import is_groq_model

    if not model or is_groq_model(model):
        return
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                settings.OLLAMA_BASE_URL.rstrip("/") + "/api/generate",
                json={"model": model, "keep_alive": 0, "stream": False},
            )
            response.raise_for_status()
    except httpx.HTTPError:
        raise RuntimeError(
            "Could not free the chat model's GPU memory. Wait for other model tasks to finish and retry, or turn off memory release in Image Generation settings."
        ) from None


def backend_for(model):
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Choose an image model.")
    if model.startswith("mflux:"):
        return "mflux"
    if model.startswith("diffusers:"):
        return "diffusers"
    if model.startswith(("groq:", "comfyui:")):
        raise ValueError("Choose a supported local image backend.")
    return "ollama"


def backend_id(model):
    provider = backend_for(model)
    return "mlx" if provider == "mflux" else provider


def backend_label(model):
    return {"mflux": "MLX", "diffusers": "Diffusers", "ollama": "Ollama"}[backend_for(model)]


async def is_image_model(model):
    if backend_for(model) != "ollama":
        try:
            diffusion.specification(model)
            return True
        except ValueError:
            return False
    from app.services.images import ollama_image

    try:
        await ollama_image.describe(model)
        return True
    except ValueError:
        return False


async def generation_options(model, options=None, profile=None):
    if backend_for(model) != "ollama":
        return diffusion.generation_options(model, options, profile)
    from app.services.images import ollama_image

    return ollama_image.generation_options(options, profile)


async def preflight(model):
    provider_config(model)
    if backend_for(model) == "ollama":
        from app.services.images import ollama_image

        info = await ollama_image.describe(model)
        if not info["available"]:
            raise RuntimeError(info["unavailable_reason"])
    elif not await diffusion.is_installed(model):
        raise RuntimeError("Install or repair the selected image model first.")


async def catalogue(profile=None):
    from app.services.images import ollama_image

    entries = diffusion.setup_entries(profile or settings.HARDWARE_PROFILE)
    if (profile or settings.HARDWARE_PROFILE) in {"apple_medium", "apple_large", "apple_xlarge"}:
        from app.services.images.klein_image import MODEL

        entries.append({"id": MODEL, "description": "FLUX.2 Klein 4B · Reference images · MLX"})
    # A compatible installed Diffusers model remains selectable on Apple Silicon.
    known = {entry["id"] for entry in entries}
    module = settings.get_modules().get("image_generation")
    extras = []
    if module and (profile or settings.HARDWARE_PROFILE).startswith(("apple_", "nvidia_")):
        for models in module.get_all_profile_models().values():
            for entry in models:
                if entry.id.startswith("diffusers:") and entry.id not in known:
                    extras.append(entry.to_dict())
                    known.add(entry.id)
    readiness, other_readiness, ollama_models = await asyncio.gather(
        asyncio.gather(*(diffusion.is_installed(entry["id"]) for entry in entries)),
        asyncio.gather(*(diffusion.is_installed(entry["id"]) for entry in extras)),
        ollama_image.models(profile),
    )
    models = []
    for entry, ready in [
        *zip(entries, readiness),
        *((entry, ready) for entry, ready in zip(extras, other_readiness) if ready),
    ]:
        reason = None
        try:
            provider_config(entry["id"])
        except RuntimeError as exc:
            reason = str(exc)
        models.append(
            {
                "id": entry["id"],
                "title": entry.get("description", entry["id"]),
                "backend": backend_id(entry["id"]),
                "installed": ready,
                "available": ready and reason is None,
                "unavailable_reason": reason,
                **diffusion.capabilities(entry["id"], profile),
            }
        )
    for entry in ollama_models:
        try:
            provider_config(entry["id"])
        except RuntimeError as exc:
            entry = {**entry, "available": False, "unavailable_reason": str(exc)}
        models.append(entry)
    return models


def provider_config(model, providers_cfg=None):
    providers = _providers_config() if providers_cfg is None else providers_cfg
    provider = backend_for(model)
    config = (providers or {}).get(
        provider, (providers or {}).get("diffusers", {}) if provider == "mflux" else {}
    )
    if not config.get("enabled", True):
        raise RuntimeError(f"Enable {backend_label(model)} in Brain → Tools → Image Generation.")
    return config


async def generate(
    prompt,
    model=None,
    providers_cfg=None,
    *,
    on_progress=None,
    seed=None,
    chat_model=None,
    options=None,
    image=None,
    strength=0.6,
    mask=None,
    working=None,
    references=None,
):
    providers_cfg = _providers_config() if providers_cfg is None else providers_cfg
    resolved = model or settings.resolve_model("default_image_gen")
    provider = backend_for(resolved)
    if provider != "ollama":
        try:
            diffusion.specification(resolved)
        except ValueError:
            raise ValueError(
                "Choose an image generation model supported by this hardware profile."
            ) from None
    if references:
        from app.services.images.klein_image import MODEL

        if resolved != MODEL:
            raise ValueError("Select Klein MLX to combine numbered reference images.")
    config = provider_config(resolved, providers_cfg)
    if provider == "ollama":
        from app.services.images import ollama_image

        if image is not None or mask is not None or working is not None:
            raise ValueError(
                "This Ollama image API supports text-to-image only. Choose an editing-capable model for reference images or masks."
            )
        # Check support before unloading chat or starting expensive inference.
        info = await ollama_image.describe(resolved)
        if not info["available"]:
            raise RuntimeError(info["unavailable_reason"])
    if chat_model and config.get("release_chat_model", True):
        if on_progress:
            on_progress({"event": "status", "message": "Freeing memory for image generation"})
        await release_chat_memory(chat_model)
    if provider == "ollama":
        generator = ollama_image.generate
    else:
        generator = diffusion.generate
    return await generator(
        prompt,
        resolved,
        seed=seed,
        on_progress=on_progress,
        timeout=float(config.get("timeout_s", DEFAULT_TIMEOUT_S)),
        **({"image": image, "strength": strength} if image is not None else {}),
        **({"mask": mask} if mask is not None else {}),
        **({"working": working} if working is not None else {}),
        **({"references": references} if references else {}),
        **({"options": options} if options is not None else {}),
    )

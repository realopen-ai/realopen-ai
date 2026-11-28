"""Dispatch image generation to the managed local Diffusers runtime."""

import httpx

from app.config import settings
from app.services import diffusion

DEFAULT_TIMEOUT_S = 600.0


def _providers_config():
    from app.agent.tools import config_store

    config = config_store.get_tool_config("use_image_gen") or {}
    return (config.get("custom") or {}).get("providers") or {}


async def release_chat_memory(model):
    from app.services.providers import is_groq_model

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
):
    providers_cfg = _providers_config() if providers_cfg is None else providers_cfg
    resolved = model or settings.resolve_model("default_image_gen")
    if not resolved or not resolved.startswith(("diffusers:", "mflux:")):
        # Migrate old Ollama task/tool overrides to the current profile default.
        resolved = settings.resolve_model("default_image_gen")
    if resolved.startswith("diffusers:") and settings.HARDWARE_PROFILE.startswith("apple_"):
        resolved = settings.resolve_model("default_image_gen")
    try:
        diffusion.specification(resolved)
    except ValueError:
        raise ValueError(
            "Choose an image generation model supported by this hardware profile."
        ) from None
    provider = "mflux" if resolved.startswith("mflux:") else "diffusers"
    config = (providers_cfg or {}).get(provider, (providers_cfg or {}).get("diffusers", {}))
    if not config.get("enabled", True):
        raise RuntimeError(
            f"Enable {'MLX' if provider == 'mflux' else 'Diffusers'} in Brain → Tools → Image Generation."
        )
    if chat_model and config.get("release_chat_model", True):
        if on_progress:
            on_progress({"event": "status", "message": "Freeing memory for image generation"})
        await release_chat_memory(chat_model)
    return await diffusion.generate(
        prompt,
        resolved,
        seed=seed,
        on_progress=on_progress,
        timeout=float(config.get("timeout_s", DEFAULT_TIMEOUT_S)),
        **({"image": image, "strength": strength} if image is not None else {}),
        **({"mask": mask} if mask is not None else {}),
        **({"options": options} if options is not None else {}),
    )

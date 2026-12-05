"""Shared Studio and chat entry point for managed video jobs."""

import asyncio
import base64

from app.config import settings
from app.services.images import input as image_input, studio as image_studio
from app.services.video import jobs as video_jobs, runtime as video_runtime
from app.services.video.inference.catalog import PROFILES, selection


class VideoUnavailable(RuntimeError):
    pass


async def submit(
    *, prompt, image=None, image_id=None, model=None, seconds=2, seed=None, chat_model=None
):
    if (
        not settings.is_module_enabled("video_generation")
        or settings.HARDWARE_PROFILE not in PROFILES
    ):
        raise VideoUnavailable("Enable Video Generation on a supported hardware profile.")
    selected, _ = selection(model, settings.HARDWARE_PROFILE)
    status = await video_runtime.status(selected)
    if not status["eligible"] or not status["installed"]:
        raise VideoUnavailable(
            "Enable Video Generation and install the selected model on a compatible runtime."
        )
    if type(seconds) is not int or not 1 <= seconds <= 30:
        raise ValueError("Choose a whole-number duration between 1 and 30 seconds.")
    choice = next((entry for entry in status.get("models", []) if entry.get("id") == selected), {})
    if seconds > 2 and choice.get("continuation") is not True:
        raise VideoUnavailable("Long videos require the LTX-Video 2B MLX continuation runtime.")
    if (image is None) == (image_id is None):
        raise ValueError("Choose one starting image.")
    if image_id is not None:
        data = await asyncio.to_thread(image_studio.read_image, image_id)
        image = base64.b64encode(data).decode()
    prepared = await asyncio.to_thread(image_input.prepare, image, (768, 480))
    if chat_model:
        from app.services.images.generation import release_chat_memory

        try:
            await release_chat_memory(chat_model)
        except RuntimeError as exc:
            raise VideoUnavailable(
                "Could not free the chat model's memory for video generation. Retry when other model tasks have finished."
            ) from exc
    return video_jobs.create(
        "generate",
        {
            "prompt": prompt,
            "model": selected,
            "seconds": seconds,
            "seed": seed,
            "image_id": str(image_id) if image_id is not None else None,
        },
        prepared,
    )


async def submit_continuation(
    *, source_id, prompt, seconds=2, seed=None, model=None, chat_model=None
):
    from app.services.video import continuation as video_continuation

    if not settings.is_module_enabled("video_generation"):
        raise VideoUnavailable("Enable Video Generation before extending a clip.")
    selected, _ = selection(model or video_runtime.MODEL, settings.HARDWARE_PROFILE)
    status = await video_runtime.status(selected)
    choice = next((entry for entry in status.get("models", []) if entry.get("id") == selected), {})
    if not status["eligible"] or not status["installed"] or choice.get("continuation") is not True:
        raise VideoUnavailable(
            "Install the LTX-Video 2B MLX model and restart the native runtime to enable continuation."
        )
    if type(seconds) is not int or not 1 <= seconds <= 30:
        raise ValueError("Choose a whole-number duration between 1 and 30 seconds.")
    await video_continuation.inspect(source_id, seconds)
    if chat_model:
        from app.services.images.generation import release_chat_memory

        await release_chat_memory(chat_model)
    return video_jobs.create(
        "continue",
        {
            "source_id": str(source_id),
            "prompt": prompt,
            "seconds": seconds,
            "seed": seed,
            "model": selected,
        },
    )

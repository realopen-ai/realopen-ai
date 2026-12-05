"""Agent entry point and settings for the managed local Diffusers worker."""

import asyncio
import logging
import json
import time
from base64 import b64decode, b64encode
from uuid import UUID
from uuid import uuid4

from app.agent.base import BaseTool, ToolResult, ToolCall, ToolType, tool_registry
from app.agent.tools.config_base import (
    ConfigField,
    ToolConfigDefinition,
    register_config,
)
from app.services.images import generation as image_gen_service, diffusion, input as image_input

logger = logging.getLogger(__name__)


class ImageGenTool(BaseTool):
    name = "use_image_gen"
    display_name = "Image Generation"
    description = "With the Klein MLX model, combine up to three attached images using reference_images in prompt order (image 1, image 2, image 3). Use this without strength or masks. Generate an image locally from a text description. Use a concise English visual prompt describing the subject, composition, and style. Preserve any text the user wants drawn verbatim. To transform an existing image, select its 1-based reference_image from this turn or a lens_image_id returned by search_images in this turn. Describe the entire desired result; img2img is guided regeneration, not precise instruction editing. Higher strength changes the source more. For inpainting, also select mask_reference_image from the current attachments: white edits and black preserves. Never invent a mask; ask the user to paint one in Images or attach it when needed."
    tool_type = ToolType.IMAGE_GEN

    def get_parameters(self):
        return {
            "prompt": {
                "type": "string",
                "maxLength": 4000,
                "description": "Detailed description of the image to generate",
            },
            "mask_reference_image": {
                "type": "integer",
                "minimum": 1,
                "description": "Optional 1-based attached black-and-white edit mask matching the source dimensions. White edits, black preserves. Requires a source image.",
            },
            "reference_images": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1},
                "minItems": 1,
                "maxItems": 3,
                "description": "Klein MLX only: 1-based attachment indices in the order referred to as image 1, image 2, image 3 in the prompt. Do not combine with strength, reference_image, lens_image_id or a mask.",
            },
            "reference_image": {
                "type": "integer",
                "minimum": 1,
                "description": "Optional 1-based image attached to this turn to transform.",
            },
            "lens_image_id": {
                "type": "string",
                "description": "Optional image_id returned by search_images in this turn to transform. Use this OR reference_image.",
            },
            "strength": {
                "type": "number",
                "minimum": 0.1,
                "maximum": 1,
                "description": "Change strength: defaults to 1 for painted-area replacement, 0.6 for whole-image img2img. Lower preserves more of the source; higher changes it more.",
            },
            "seed": {
                "type": "integer",
                "minimum": 0,
                "maximum": 2**32 - 1,
                "description": "Optional seed for reproducible generation settings.",
            },
        }

    def get_required_params(self):
        return ["prompt"]

    async def execute(
        self,
        *,
        prompt,
        seed=None,
        reference_image=None,
        reference_images=None,
        lens_image_id=None,
        strength=None,
        mask_reference_image=None,
        _images=(),
        _lens_matches=(),
        **kwargs,
    ):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
            return self.invalid_arguments("Describe the image in 1–4000 characters.")
        if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
            return self.invalid_arguments("Use a whole-number seed between 0 and 4294967295.")
        from app.agent.tools import config_store

        resolved_model = await config_store.resolve_tool_model(self.name, task="image")
        references = None
        if reference_images is not None:
            from app.services.images import klein_image

            if resolved_model != klein_image.MODEL:
                return self.invalid_arguments(
                    "Choose Klein MLX in the image model settings to combine numbered references."
                )
            if any(
                value is not None
                for value in (reference_image, lens_image_id, mask_reference_image, strength)
            ):
                return self.invalid_arguments(
                    "Use numbered references without a mask, strength or a separate source image."
                )
            if (
                not isinstance(reference_images, list)
                or not 1 <= len(reference_images) <= 3
                or any(
                    type(index) is not int or not 1 <= index <= len(_images)
                    for index in reference_images
                )
            ):
                return self.invalid_arguments(
                    "Choose one to three attached images in prompt order."
                )
            try:
                data = [
                    _images[index - 1].partition(",")[2]
                    if _images[index - 1].startswith("data:")
                    else _images[index - 1]
                    for index in reference_images
                ]
                references = [
                    b64encode(value).decode()
                    for value in await asyncio.to_thread(klein_image.normalize_references, data)
                ]
            except ValueError as exc:
                return self.invalid_arguments(str(exc))
        source = None
        if reference_image is not None and lens_image_id is not None:
            return self.invalid_arguments("Choose one source image.")
        if reference_image is not None:
            if type(reference_image) is not int or not 1 <= reference_image <= len(_images):
                return self.invalid_arguments("Choose a reference_image attached to this turn.")
            source = _images[reference_image - 1]
            if source.startswith("data:"):
                source = source.partition(",")[2]
        if lens_image_id is not None:
            if not isinstance(lens_image_id, str) or lens_image_id not in _lens_matches:
                return self.invalid_arguments("Choose a Lens image returned in this turn.")
            from app.db.models import LensImage
            from app.db.session import async_session_factory
            from app.services.lens.index import source_bytes

            try:
                async with async_session_factory() as db:
                    image = await db.get(LensImage, UUID(lens_image_id))
                    if image is None:
                        raise FileNotFoundError
                    source = b64encode(await source_bytes(db, image)).decode()
            except (OSError, ValueError):
                return self.invalid_arguments("The source image is no longer available.")
        if strength is None:
            strength = 1.0 if mask_reference_image is not None else 0.6
        if source is not None:
            try:
                if image_gen_service.backend_for(resolved_model) == "ollama":
                    return self.invalid_arguments(
                        "This Ollama image API supports text-to-image only. Choose an editing-capable model for source images or masks."
                    )
                steps = diffusion.specification(resolved_model)["steps"]
                image_input.validate_strength(strength, steps)
                source = b64encode(await asyncio.to_thread(image_input.prepare, source)).decode()
            except ValueError as exc:
                return self.invalid_arguments(str(exc))
        mask = None
        if mask_reference_image is not None:
            if source is None:
                return self.invalid_arguments("Inpainting requires a source image.")
            if type(mask_reference_image) is not int or not 1 <= mask_reference_image <= len(
                _images
            ):
                return self.invalid_arguments("Choose an edit mask attached to this turn.")
            encoded_mask = _images[mask_reference_image - 1]
            if encoded_mask.startswith("data:"):
                encoded_mask = encoded_mask.partition(",")[2]
            try:
                mask = b64encode(
                    await asyncio.to_thread(
                        image_input.prepare_mask, encoded_mask, b64decode(source)
                    )
                ).decode()
            except ValueError as exc:
                return self.invalid_arguments(str(exc))
        start = time.time()
        parent_id = kwargs.get("_parent_tool_call_id", f"tc-image-{uuid4().hex}")
        tool_call = ToolCall(
            id=parent_id,
            type=self.tool_type,
            name=self.name,
            title="Generating image",
            started_at=start,
        )
        queue = kwargs.get("_event_queue")

        def progress(event):
            if queue is None or event["event"] not in {"progress", "status"}:
                return
            stage = event.get("stage") or event.get("message", "Generating image")
            queue.put_nowait(
                {
                    "id": parent_id,
                    "type": "image_gen",
                    "status": "running",
                    "title": "Generating image",
                    "output": stage,
                    "progress": {
                        "stage": stage,
                        "completed": event.get("completed", 0),
                        "total": event.get("total", 0),
                    },
                }
            )

        try:
            outcome = await image_gen_service.generate(
                prompt,
                model=resolved_model,
                seed=seed,
                **({"image": source, "strength": strength} if source is not None else {}),
                **({"mask": mask} if mask is not None else {}),
                **({"references": references} if references else {}),
                on_progress=progress,
                chat_model=kwargs.get("_chat_model"),
            )
            tool_call.status = "completed"
            tool_call.completed_at = time.time()
            tool_call.image_description = prompt
            ident = uuid4().hex
            tool_call.gen_results = [
                {
                    "type": "image",
                    "data": b64encode(outcome["image"]).decode(),
                    "filename": f"generated-{ident[:8]}.png",
                    "id": ident,
                    "created_at": time.time(),
                    "model": outcome.get("model", resolved_model),
                    **(
                        {"mode": "references", "reference_count": len(references)}
                        if references
                        else {}
                    ),
                    **(
                        {"mode": "inpaint" if mask is not None else "img2img", "strength": strength}
                        if source is not None
                        else {}
                    ),
                    **{
                        key: outcome[key]
                        for key in (
                            "seed",
                            "width",
                            "height",
                            "original_data",
                            "original_width",
                            "original_height",
                            "upscaler",
                        )
                        if key in outcome
                    },
                }
            ]
            receipt = {
                "status": "generated",
                "prompt": prompt,
                **{
                    key: value
                    for key, value in tool_call.gen_results[0].items()
                    if key not in {"type", "data", "original_data"}
                },
            }
            return ToolResult(True, json.dumps(receipt, ensure_ascii=False), tool_call)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Image generation failed")
            tool_call.status = "error"
            tool_call.completed_at = time.time()
            tool_call.error = str(exc)
            return ToolResult(False, f"Image generation failed: {exc}", tool_call)


def _validate_image_gen_custom(custom):
    if not isinstance(custom, dict) or not isinstance(custom.get("providers", {}), dict):
        raise ValueError("Image generation settings must be an object.")
    for name, value in custom.get("providers", {}).items():
        # Provider selection follows the selected model; settings remain backend-specific.
        if name not in {"diffusers", "mflux", "ollama"}:
            raise ValueError("Choose a supported local provider. ComfyUI is not available yet.")
        if not isinstance(value, dict):
            raise ValueError("Provider settings must be an object.")
        if "enabled" in value and not isinstance(value["enabled"], bool):
            raise ValueError("Enabled must be a boolean.")
        if name == "ollama" and value.get("base_url") is not None:
            from urllib.parse import urlsplit

            base = value["base_url"]
            if (
                not isinstance(base, str)
                or urlsplit(base).scheme not in {"http", "https"}
                or not urlsplit(base).hostname
            ):
                raise ValueError("Legacy Ollama base_url must be an HTTP or HTTPS URL.")
        if "release_chat_model" in value and not isinstance(value["release_chat_model"], bool):
            raise ValueError("Memory release must be enabled or disabled.")
        timeout = value.get("timeout_s", 600)
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not 1 <= timeout <= 7200
        ):
            raise ValueError("Generation timeout must be between 1 and 7200 seconds.")
    return custom


def _profile_models():
    return [
        {
            "title": ident.split(":", 1)[1],
            "precision": "Q8" if ident.startswith("mflux:") else "FP16",
        }
        for ident in diffusion.specifications()
    ]


IMAGE_GEN_CONFIG = ToolConfigDefinition(
    tool_name=ImageGenTool.name,
    display_name=ImageGenTool.display_name,
    description=ImageGenTool.description,
    model_task_slot="image",
    profile_models=_profile_models,
    custom_defaults={
        "providers": {"diffusers": {"enabled": True, "timeout_s": 600, "release_chat_model": True}}
    },
    custom_schema=[
        {
            "key": "providers",
            "label": "Providers",
            "fields": [
                field.to_dict()
                for provider in ("diffusers", "mflux", "ollama")
                for field in (
                    ConfigField(f"providers.{provider}.enabled", "Enabled", "bool"),
                    ConfigField(
                        f"providers.{provider}.release_chat_model",
                        "Free chat model memory",
                        "bool",
                        default=True,
                    ),
                    ConfigField(
                        f"providers.{provider}.timeout_s",
                        "Timeout (s)",
                        "int",
                        default=600,
                        help="Maximum image generation time.",
                    ),
                )
            ],
        }
    ],
    validate_custom=_validate_image_gen_custom,
)
register_config(IMAGE_GEN_CONFIG)
tool_registry.register(ImageGenTool())

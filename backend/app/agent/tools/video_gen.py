"""Animate a trusted chat image through the shared Studio video queue."""

import asyncio
import json
import logging
import time
from uuid import UUID, uuid4

from app.agent.base import BaseTool, ToolCall, ToolResult, ToolType, tool_registry
from app.agent.tools.config_base import ToolConfigDefinition, register_config
from app.config import settings
from app.services.video import generation as video_generation, jobs as video_jobs
from app.services.video.inference.catalog import MODELS, PROFILES

logger = logging.getLogger(__name__)


class VideoGenTool(BaseTool):
    name = "use_video_gen"
    display_name = "Video Generation"
    description = (
        "Generate a 720p video locally from a starting image and an English motion prompt. "
        "Choose reference_image (1-based image attached to this turn) OR image_id returned by "
        "use_image_gen in this turn. For text-only requests, first use use_image_gen to create a "
        "starting frame, then pass its returned id here. Never invent an image id or use a file path or URL. "
        "To extend an existing Studio clip, use video_id (a Studio video id returned by this tool) "
        "instead of an image. Base generation is silent; extensions retain source audio and add silence. Continuation uses the final 17 frames, requires the 2B MLX model, "
        "and appends the requested duration to a new combined clip up to 30 seconds. "
        "Requests longer than 2 seconds are split into small segments automatically; they require the 2B MLX model. "
        "Clips are saved in the Studio video library and shown in chat. "
        "Describe subject movement and camera motion. Omit model to use the hardware profile default; "
        "only change it when requested. Models must already be installed in Settings."
    )
    tool_type = ToolType.VIDEO_GEN

    def get_parameters(self):
        return {
            "prompt": {
                "type": "string",
                "maxLength": 2000,
                "description": "Motion, camera movement, and desired scene behavior.",
            },
            "reference_image": {
                "type": "integer",
                "minimum": 1,
                "description": "1-based image attached to the current turn.",
            },
            "image_id": {
                "type": "string",
                "description": "Image id returned by use_image_gen in this turn.",
            },
            "video_id": {
                "type": "string",
                "description": "Studio video UUID to extend; use instead of either image source.",
            },
            "seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": 30,
                "description": "Whole seconds: total generation duration or additional duration when extending. Defaults to 2; maximum combined clip is 30 seconds.",
            },
            "seed": {"type": "integer", "minimum": 0, "maximum": 2**32 - 1},
            "model": {
                "type": "string",
                "enum": list(MODELS),
                "description": "Optional installed video model; omit for the profile default.",
            },
        }

    def get_required_params(self):
        return ["prompt"]

    async def execute(
        self,
        *,
        prompt,
        reference_image=None,
        image_id=None,
        video_id=None,
        seconds=2,
        seed=None,
        model=None,
        _images=(),
        _generated_images=None,
        **kwargs,
    ):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000:
            return self.invalid_arguments("Describe the motion in 1–2000 characters.")
        if type(seconds) is not int or not 1 <= seconds <= 30:
            return self.invalid_arguments(
                "Choose a whole-number duration between 1 and 30 seconds."
            )
        if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
            return self.invalid_arguments("Use a whole-number seed between 0 and 4294967295.")
        if model is not None and (not isinstance(model, str) or model not in MODELS):
            return self.invalid_arguments("Choose a supported video model.")
        if sum(value is not None for value in (reference_image, image_id, video_id)) != 1:
            return self.invalid_arguments(
                "Choose one starting image or one Studio video to extend."
            )
        source = None
        if video_id is not None:
            try:
                if not isinstance(video_id, str):
                    raise ValueError
                video_id = str(UUID(video_id))
            except ValueError:
                return self.invalid_arguments("Choose a Studio video id returned by this tool.")
        elif reference_image is not None:
            if type(reference_image) is not int or not 1 <= reference_image <= len(_images):
                return self.invalid_arguments("Choose a reference_image attached to this turn.")
            source = _images[reference_image - 1]
        else:
            if not isinstance(image_id, str) or image_id not in (_generated_images or {}):
                return self.invalid_arguments(
                    "Choose an image id returned by use_image_gen in this turn."
                )
            source = _generated_images[image_id]
        if video_id is None and not isinstance(source, str):
            return self.invalid_arguments("Choose a valid starting image.")
        if source is not None and source.startswith("data:"):
            source = source.partition(",")[2]
        call = ToolCall(
            id=kwargs.get("_parent_tool_call_id") or f"tc-video-{uuid4().hex}",
            type=self.tool_type,
            name=self.name,
            title="Generating video",
            started_at=time.time(),
        )
        queue = kwargs.get("_event_queue")

        def progress(event):
            if queue is not None:
                stage = event.get("message") or event.get("stage") or "Generating video"
                queue.put_nowait(
                    {
                        "id": call.id,
                        "type": self.tool_type.value,
                        "status": "running",
                        "title": call.title,
                        "output": stage,
                        "progress": {
                            "stage": stage,
                            "completed": event.get("step") or 0,
                            "total": event.get("steps") or 0,
                        },
                    }
                )

        try:
            job = (
                await video_generation.submit_continuation(
                    source_id=video_id,
                    prompt=prompt,
                    model=model,
                    seconds=seconds,
                    seed=seed,
                    chat_model=kwargs.get("_chat_model"),
                )
                if video_id
                else await video_generation.submit(
                    prompt=prompt,
                    image=source,
                    model=model,
                    seconds=seconds,
                    seed=seed,
                    chat_model=kwargs.get("_chat_model"),
                )
            )
            asset = await video_jobs.wait(job["id"], progress)
            call.status = "completed"
            call.completed_at = time.time()
            call.gen_results = [
                {
                    "type": "video",
                    "id": asset["id"],
                    "title": asset["name"],
                    "media_url": asset["media_url"],
                    "download_url": asset["media_url"] + "?download=true",
                    "filename": "studio-video.mp4",
                    "format": "mp4",
                    "width": asset["width"],
                    "height": asset["height"],
                    "duration": asset["duration"],
                    "recipe": asset["recipe"],
                }
            ]
            return ToolResult(
                True, json.dumps({"status": "generated", **call.gen_results[0]}), call
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Chat video generation failed")
            message = (
                str(exc)
                if type(exc) in {ValueError, RuntimeError, video_generation.VideoUnavailable}
                else "Video generation failed. Check the runtime and retry."
            )
            return ToolResult(False, message, call)


register_config(
    ToolConfigDefinition(
        tool_name=VideoGenTool.name,
        display_name=VideoGenTool.display_name,
        description=VideoGenTool.description,
        profile_models=lambda: [
            {"title": MODELS[ident]["label"], "precision": "8-bit"}
            for ident in PROFILES.get(settings.HARDWARE_PROFILE, ())
        ],
    )
)
tool_registry.register(VideoGenTool())

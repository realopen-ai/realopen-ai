"""Loopback-only bridge for the managed native video runtime."""

from contextlib import aclosing
import json
import logging
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from app.core.request_limits import ImageBodyRoute
from app.services.video.schemas import Generate
from app.services.images import input as image_input
from app.services.video import runtime as video_runtime
import base64
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

router = APIRouter(prefix="/v1/video", route_class=ImageBodyRoute)
logger = logging.getLogger(__name__)


class Install(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, max_length=100)
    profile: (
        Literal[
            "apple_medium",
            "apple_large",
            "apple_xlarge",
            "nvidia_medium",
            "nvidia_large",
            "nvidia_xlarge",
        ]
        | None
    ) = None


class HostGenerate(Generate):
    seconds: Literal[1, 2] = 2
    exact_frames: bool = Field(default=False, strict=True)
    profile: (
        Literal[
            "apple_medium",
            "apple_large",
            "apple_xlarge",
            "nvidia_medium",
            "nvidia_large",
            "nvidia_xlarge",
        ]
        | None
    ) = None


class HostContinue(Install):
    video: str = Field(min_length=1, max_length=12_000_000)
    prompt: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    seconds: Literal[1, 2] = 2
    seed: int = Field(ge=0, le=2**32 - 1)


@router.get("/status")
async def status(profile: str | None = None, model: str | None = None):
    try:
        return video_runtime.local_status(profile, model)
    except ValueError:
        from fastapi import HTTPException

        raise HTTPException(422, "Choose a supported video model and hardware profile.") from None


def response(operation, payload):
    async def stream():
        try:
            async with aclosing(video_runtime.local_events(operation, **payload)) as events:
                async for event in events:
                    yield json.dumps(event) + "\n"
        except (OSError, RuntimeError, ValueError):
            logger.exception("Video host failed")
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "Video runtime failed. Please retry.",
                    }
                )
                + "\n"
            )

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.post("/install")
async def install(request: Install):
    return response("install", request.model_dump())


@router.post("/generate")
async def generate(request: HostGenerate):
    if not request.image or request.image_id:
        from fastapi import HTTPException

        raise HTTPException(422, "A starting image is required")
    image = image_input.prepare(request.image, (768, 480))
    payload = request.model_dump(exclude={"image_id"})
    payload["image"] = base64.b64encode(image).decode()
    return response("generate", payload)


@router.post("/continue")
async def continue_video(request: HostContinue):
    return response("continue", request.model_dump())

"""Loopback-only bridge for the managed native video runtime."""

from contextlib import aclosing
import json
import logging
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from app.api.image_request_limits import ImageBodyRoute
from app.api.video import Generate
from app.services import image_input, video_runtime
import base64
from pydantic import BaseModel, ConfigDict
from typing import Literal

router = APIRouter(prefix="/v1/video", route_class=ImageBodyRoute)
logger = logging.getLogger(__name__)


class Install(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: Literal["apple_medium", "apple_large", "apple_xlarge"] | None = None


class HostGenerate(Generate):
    profile: Literal["apple_medium", "apple_large", "apple_xlarge"] | None = None


@router.get("/status")
async def status(profile: str | None = None):
    return {"eligible": video_runtime.eligible(profile), "installed": video_runtime.installed()}


def response(operation, payload):
    async def stream():
        try:
            async with aclosing(video_runtime.local_events(operation, **payload)) as events:
                async for event in events:
                    yield json.dumps(event) + "\n"
        except (OSError, RuntimeError, ValueError) as exc:
            logger.exception("Video host failed")
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": str(exc)
                        if isinstance(exc, (ValueError, RuntimeError))
                        else "Video runtime failed. Please retry.",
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

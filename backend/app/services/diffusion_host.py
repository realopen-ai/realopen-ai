"""Loopback host API. The container never performs Metal/CUDA inference."""

import json
from contextlib import aclosing

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal

from app.services import diffusion

from app.api.image_request_limits import ImageBodyRoute

router = APIRouter(prefix="/v1/images", route_class=ImageBodyRoute)


class ImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=200)
    prompt: str = Field(default="", max_length=4000)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    timeout: float = Field(default=600, ge=1, le=7200)
    profile: str | None = None
    image: str | None = Field(default=None, max_length=28_000_000)
    upscaler: Literal["span", "realesrgan"] = "span"
    options: dict | None = None
    mask: str | None = Field(default=None, max_length=28_000_000)
    references: list[str] | None = Field(default=None, min_length=1, max_length=3)
    strength: float = Field(default=0.6, ge=0.1, le=1)


@router.get("/status")
async def status(model: str, profile: str | None = None):
    return {
        "installed": diffusion.installed(model, profile),
        "capabilities": {
            **diffusion.capabilities(model, profile),
            "inpainting_version": diffusion.INPAINTING_VERSION,
        },
    }


def response(operation, request):
    async def stream():
        try:
            async with aclosing(
                diffusion.local_events(operation, **request.model_dump())
            ) as events:
                async for event in events:
                    yield json.dumps(event) + "\n"
        except (ValueError, RuntimeError, OSError) as exc:
            yield json.dumps({"event": "error", "message": str(exc)}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.post("/generate")
async def generate(request: ImageRequest):
    return response("generate", request)


@router.post("/install")
async def install(request: ImageRequest):
    return response("install", request)


@router.post("/upscale")
async def upscale(request: ImageRequest):
    return response("upscale", request)

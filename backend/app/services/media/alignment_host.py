"""Bounded loopback-only subtitle alignment endpoints for container backends."""

from contextlib import aclosing
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from app.services.media import alignment

router = APIRouter(prefix="/v1/subtitle-alignment")
logger = logging.getLogger(__name__)


@router.get("/status")
async def status():
    return alignment.local_status()


def response(operation, payload):
    async def stream():
        try:
            async with aclosing(alignment.local_events(operation, **payload)) as events:
                async for event in events:
                    yield json.dumps(event) + "\n"
        except (OSError, RuntimeError, ValueError):
            logger.exception("Subtitle alignment host failed")
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "Subtitle alignment failed. Check the native runtime log.",
                    }
                )
                + "\n"
            )

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.post("/install")
async def install():
    return response("install", {})


@router.post("/align")
async def align(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > alignment.MAX_BODY:
            raise HTTPException(413, "Alignment batch is too large.")
        body.extend(chunk)
    try:
        value = alignment.AlignmentRequest.model_validate_json(body)
    except ValueError:
        raise HTTPException(
            422, "Choose valid audio, transcript, and alignment language."
        ) from None
    return response("align", value.model_dump())

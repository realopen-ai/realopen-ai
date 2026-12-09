"""Bound image JSON bodies before validation allocates base64 fields."""

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

MAX_IMAGE_BODY = 56_100_000  # Two bounded 28M base64 fields plus request metadata.


class ImageBodyRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def bounded(request: Request):
            if request.method == "POST" and request.url.path.endswith("/generate"):
                length = request.headers.get("content-length")
                if length is not None:
                    try:
                        count = int(length)
                    except ValueError:
                        raise HTTPException(400, "Invalid request size.") from None
                    if count < 0 or count > MAX_IMAGE_BODY:
                        raise HTTPException(413, "Image request exceeds the supported size.")
                chunks = bytearray()
                async for chunk in request.stream():
                    if len(chunks) + len(chunk) > MAX_IMAGE_BODY:
                        raise HTTPException(413, "Image request exceeds the supported size.")
                    chunks.extend(chunk)
                request._body = bytes(chunks)
            return await handler(request)

        return bounded

"""Studio converter endpoints; all work and files stay local."""

import asyncio
import json
import logging
from contextlib import suppress
from uuid import UUID
import shutil
from pydantic import BaseModel, Field, ConfigDict

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.routing import APIRoute
from app.services.media import converter
from app.services.media import conversion_archive

logger = logging.getLogger(__name__)


class UploadLimitRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def bounded(request):
            if request.method == "POST" and request.url.path.endswith("/upload"):
                limit = converter.MAX_UPLOAD + 1024**2
                length = request.headers.get("content-length")
                if length is not None:
                    try:
                        size = int(length)
                    except ValueError:
                        raise HTTPException(400, "Invalid upload size.") from None
                    if size < 0 or size > limit:
                        raise HTTPException(413, "Choose a file under 100 MiB.")
                receive = request._receive
                total = 0

                async def counted():
                    nonlocal total
                    message = await receive()
                    total += len(message.get("body", b""))
                    if total > limit:
                        raise HTTPException(413, "Choose a file under 100 MiB.")
                    return message

                request._receive = counted
            return await handler(request)

        return bounded


router = APIRouter(prefix="/studio/converter", tags=["studio"], route_class=UploadLimitRoute)


@router.get("/config")
async def config():
    return await asyncio.to_thread(converter.config)


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    task = asyncio.create_task(converter.upload(file))
    try:
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Upload cancelled.")
            await asyncio.wait({task}, timeout=0.2)
        return await task
    except ValueError as exc:
        # Only allowlisted validation messages are supplied by our service.
        raise HTTPException(
            422,
            "This file could not be read. Use a supported media file under 100 MiB, up to 30 minutes and 8192 pixels per side, or an unprotected PDF of up to 200 pages.",
        ) from exc
    except (OSError, RuntimeError, TimeoutError) as exc:
        logger.exception("Media inspection failed")
        raise HTTPException(
            503, "Media inspection is unavailable. Run runtime setup to install FFmpeg, then retry."
        ) from exc
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await file.close()


@router.post("/{ident}/convert")
async def convert(ident: UUID, options: converter.Options):
    try:
        await asyncio.to_thread(converter.load, ident)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(404, "This upload has expired. Choose the file again.") from exc

    async def stream():
        update = asyncio.Queue(maxsize=1)

        def progress(percent):
            if update.full():
                update.get_nowait()
            update.put_nowait(percent)

        task = asyncio.create_task(converter.convert(ident, options, progress))
        try:
            yield json.dumps({"event": "status", "stage": "waiting"}) + "\n"
            while not task.done():
                await asyncio.wait({task}, timeout=0.3)
                if not update.empty():
                    yield json.dumps({"event": "progress", "percent": update.get_nowait()}) + "\n"
            result = await task
            yield json.dumps({"event": "complete", "result": result}) + "\n"
        except converter.TrimRangeError:
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "The trim range is outside this file or exceeds the 30-second GIF limit. Adjust the start/end times and retry.",
                    }
                )
                + "\n"
            )
        except converter.FrameLimitError:
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "This would export too many images. Choose a longer interval, a shorter segment, or smaller dimensions.",
                    }
                )
                + "\n"
            )
        except converter.TargetSizeError:
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "This file cannot be made that small. Choose a larger target size, smaller dimensions, or a shorter segment.",
                    }
                )
                + "\n"
            )
        except (OSError, RuntimeError, ValueError, TimeoutError, KeyError) as exc:
            logger.warning("Media conversion failed", exc_info=exc)
            yield (
                json.dumps(
                    {
                        "event": "error",
                        "message": "Conversion could not finish. Try another format, a smaller size, or upload the file again.",
                    }
                )
                + "\n"
            )
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )


class ArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[UUID] = Field(min_length=1, max_length=12)


class ArchiveResponse(FileResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await asyncio.to_thread(shutil.rmtree, self.path.parent, True)


@router.post("/archive")
async def archive(body: ArchiveRequest):
    if len(set(body.ids)) != len(body.ids):
        raise HTTPException(422, "Choose each completed result only once.")
    try:
        path = await conversion_archive.create(body.ids)
    except conversion_archive.ArchiveTooLarge as exc:
        raise HTTPException(
            413, "The selected results exceed 512 MiB. Download them individually."
        ) from exc
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(
            404,
            "A result is unavailable or expired. Upload and convert it again before downloading the ZIP.",
        ) from exc
    return ArchiveResponse(
        path,
        media_type="application/zip",
        filename="converted-media.zip",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/combine")
async def combine(body: ArchiveRequest):
    if len(set(body.ids)) != len(body.ids):
        raise HTTPException(422, "Choose each image only once.")
    try:
        path = await converter.combine(body.ids)
    except converter.ConversionBusy as exc:
        raise HTTPException(409, "Wait for these images to finish converting.") from exc
    except (FileNotFoundError, KeyError) as exc:
        raise HTTPException(
            404, "An image is unavailable or expired. Upload it again before combining."
        ) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("Combining images failed", exc_info=exc)
        raise HTTPException(
            422, "These images could not be combined into a PDF. Remove any damaged file and retry."
        ) from exc
    return ArchiveResponse(
        path,
        media_type="application/pdf",
        filename="images.pdf",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{ident}/download")
async def download(ident: UUID, preview: bool = False):
    try:
        path, name, mime = await asyncio.to_thread(converter.download, ident)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(
            404, "The converted file has expired. Convert the source again."
        ) from exc
    return FileResponse(
        path,
        media_type=mime,
        filename=name,
        content_disposition_type="inline" if preview else "attachment",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/{ident}", status_code=204)
async def delete(ident: UUID):
    try:
        await asyncio.to_thread(converter.delete, ident)
    except ValueError as exc:
        raise HTTPException(409, "Wait for conversion to stop before removing the file.") from exc

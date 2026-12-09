"""Explicit image enhancement; source files and saved generations remain unchanged."""

import asyncio
import base64
import io
import json
import logging
import time

import httpx
from uuid import UUID
from typing import Literal
from contextlib import aclosing, suppress

from fastapi import APIRouter, File, HTTPException, UploadFile, Request, Depends, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ImageGeneration
from app.db.session import get_db
from app.services.images import studio as image_studio, prompt_enhancer, input as image_input
from PIL import Image, UnidentifiedImageError

from app.config import settings
from app.services.images import diffusion, generation as image_gen
from app.services.images.apple_image import MODEL

from app.api.image_request_limits import ImageBodyRoute

router = APIRouter(prefix="/images", tags=["images"], route_class=ImageBodyRoute)
logger = logging.getLogger(__name__)


class EnhancePromptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prompt: str = Field(min_length=1, max_length=4000)


@router.post("/enhance-prompt")
async def enhance_prompt(body: EnhancePromptRequest, request: Request):
    job = asyncio.create_task(prompt_enhancer.enhance(body.prompt))
    try:
        while not job.done():
            if await request.is_disconnected():
                raise HTTPException(499, "Prompt enhancement cancelled.")
            await asyncio.wait({job}, timeout=0.25)
        return await job
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (TimeoutError, OSError, RuntimeError, httpx.HTTPError) as exc:
        raise HTTPException(
            503, "The local chat model could not enhance this prompt. Please try again."
        ) from exc
    finally:
        if not job.done():
            job.cancel()
            with suppress(asyncio.CancelledError):
                await job


@router.post("/upscale")
async def upscale_image(request: Request, file: UploadFile = File(...)):
    if (
        not settings.HARDWARE_PROFILE.startswith("apple_")
        or MODEL not in diffusion.specifications()
    ):
        raise HTTPException(
            409,
            "RealESRGAN enhancement is available with Apple Silicon image generation.",
        )
    providers = image_gen._providers_config()
    config = providers.get("mflux", providers.get("diffusers", {}))
    if config.get("enabled", True) is False:
        raise HTTPException(
            409, "Enable local image generation in Brain → Tools → Image Generation."
        )
    data = await file.read(20 * 1024**2 + 1)
    if not data or len(data) > 20 * 1024**2:
        raise HTTPException(422, "Choose an image under 20 MiB.")
    try:
        with Image.open(io.BytesIO(data)) as picture:
            if max(picture.size) > 2048 or picture.width * picture.height > 2048**2:
                raise HTTPException(
                    422,
                    "Use the original image, up to 2048 pixels per side and 4 megapixels.",
                )
            picture.verify()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ) as exc:
        raise HTTPException(
            422, "This image could not be read. Choose a valid image file."
        ) from exc
    parent = asyncio.current_task()

    async def cancel_disconnected():
        while True:
            if await request.is_disconnected():
                parent.cancel()
                return
            await asyncio.sleep(0.25)

    monitor = asyncio.create_task(cancel_disconnected())
    try:
        result = None
        async with aclosing(
            diffusion.events(
                "upscale",
                MODEL,
                image=base64.b64encode(data).decode(),
                upscaler="realesrgan",
                timeout=float(config.get("timeout_s", 600)),
            )
        ) as stream:
            async for event in stream:
                if event.get("event") == "done":
                    result = event
        if not result or not result.get("image"):
            raise RuntimeError("The upscaler returned no image. Please retry.")
        output = base64.b64decode(result["image"], validate=True)
        if not output or len(output) > 20 * 1024**2:
            raise RuntimeError("The enhanced image exceeds the supported size.")
        return Response(
            output,
            media_type="image/png",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="enhanced-realesrgan.png"',
            },
        )
    except (RuntimeError, ValueError, OSError):
        logger.exception("Image enhancement failed")
        raise HTTPException(503, "Image enhancement failed. Please try again.") from None
    finally:
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor


class GenerationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    width: int
    height: int
    steps: int
    upscaler: Literal["none", "span", "realesrgan"]


class ReferenceImage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    image: str | None = Field(default=None, min_length=1, max_length=16_000_000)
    generation_id: UUID | None = Field(default=None, strict=False)
    reference_index: int | None = Field(default=None, ge=1, le=3)


class PrepareModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str = Field(min_length=1, max_length=200)


@router.post("/prepare")
async def prepare_reference_model(body: PrepareModelRequest):
    from app.services.images.klein_image import MODEL as KLEIN

    if body.model != KLEIN or not settings.HARDWARE_PROFILE.startswith("apple_"):
        raise HTTPException(422, "Choose the supported Klein MLX model.")
    try:
        image_gen.provider_config(body.model)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc

    async def stream():
        try:
            async with aclosing(diffusion.events("install", body.model, timeout=600)) as events:
                async for event in events:
                    yield json.dumps(event) + "\n"
        except (ValueError, RuntimeError, OSError):
            logger.exception("Image model preparation failed")
            yield (
                json.dumps(
                    {"event": "error", "message": "Model preparation failed. Please try again."}
                )
                + "\n"
            )

    return StreamingResponse(stream(), media_type="application/x-ndjson")


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prompt: str = Field(min_length=1, max_length=4000)
    model: str = Field(min_length=1, max_length=200)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    options: GenerationSettings
    references: list[ReferenceImage] | None = Field(default=None, min_length=1, max_length=3)
    source_image: str | None = Field(default=None, max_length=28_000_000)
    source_generation_id: UUID | None = Field(default=None, strict=False)
    source_variant: Literal["original", "source"] = "original"
    mask_image: str | None = Field(default=None, max_length=28_000_000)
    mask_generation_id: UUID | None = Field(default=None, strict=False)
    strength: float = Field(default=0.6, ge=0.1, le=1)


@router.get("/config")
async def generation_config():
    models = await image_gen.catalogue(settings.HARDWARE_PROFILE)
    return {"models": models, "module_enabled": settings.is_module_enabled("image_generation")}


@router.get("/generations")
async def generations(
    limit: int = Query(default=24, ge=1, le=48),
    offset: int = Query(default=0, ge=0, le=100000),
    db: AsyncSession = Depends(get_db),
):
    rows = list(
        await db.scalars(
            select(ImageGeneration)
            .order_by(ImageGeneration.created_at.desc(), ImageGeneration.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    return {"items": [image_studio.item(row) for row in rows[:limit]], "more": len(rows) > limit}


@router.get("/generations/{ident}")
async def generation(ident: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(ImageGeneration, ident)
    if not row:
        raise HTTPException(404, "Image generation not found.")
    return image_studio.item(row)


@router.delete("/generations/{ident}", status_code=204)
async def delete_generation(ident: UUID):
    try:
        await image_studio.delete(ident)
    except OSError as exc:
        raise HTTPException(
            503,
            "The generation was removed from history, but its files could not be deleted. Retry deleting this generation.",
        ) from exc
    return Response(status_code=204)


@router.get("/generations/{ident}/image")
async def generation_image(
    ident: UUID,
    variant: Literal[
        "original",
        "enhanced",
        "thumbnail",
        "source",
        "mask",
        "reference-1",
        "reference-2",
        "reference-3",
    ] = "enhanced",
    download: bool = False,
    db: AsyncSession = Depends(get_db),
):
    if await db.get(ImageGeneration, ident) is None:
        raise HTTPException(404, "Image generation not found.")
    try:
        data = await asyncio.to_thread(image_studio.read_image, ident, variant)
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Image file is unavailable.") from exc
    headers = {"Cache-Control": "no-store"}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="image-{str(ident)[:8]}-{variant}.{"webp" if variant == "thumbnail" else "png"}"'
        )
    return Response(
        data, media_type="image/webp" if variant == "thumbnail" else "image/png", headers=headers
    )


@router.post("/generate")
async def generate_direct(body: GenerateRequest, db: AsyncSession = Depends(get_db)):
    if not body.prompt.strip():
        raise HTTPException(422, "Describe the image you want to create.")
    if not settings.is_module_enabled("image_generation"):
        raise HTTPException(409, "Enable Image Generation to create images.")
    try:
        options = await image_gen.generation_options(body.model, body.options.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        await image_gen.preflight(body.model)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if image_gen.backend_for(body.model) == "ollama" and any(
        value is not None
        for value in (
            body.source_image,
            body.source_generation_id,
            body.mask_image,
            body.mask_generation_id,
        )
    ):
        raise HTTPException(
            422,
            "This Ollama backend supports text-to-image only. Choose an editing-capable model for source images or masks.",
        )
    references = None
    if body.references is not None:
        from app.services.images import klein_image

        if body.model != klein_image.MODEL:
            raise HTTPException(422, "Choose Klein MLX to combine numbered reference images.")
        if any(
            value is not None
            for value in (
                body.source_image,
                body.source_generation_id,
                body.mask_image,
                body.mask_generation_id,
            )
        ):
            raise HTTPException(
                422, "Use numbered references or a source with an edit mask, not both."
            )
        encoded_references = []
        for reference in body.references:
            if (reference.image is None) == (reference.generation_id is None):
                raise HTTPException(422, "Choose one image for each numbered reference.")
            if reference.image is not None:
                if reference.reference_index is not None:
                    raise HTTPException(422, "A saved reference index requires a saved generation.")
                encoded_references.append(reference.image)
            else:
                row = await db.get(ImageGeneration, reference.generation_id)
                if row is None:
                    raise HTTPException(404, "A reference image is no longer available.")
                variant = (
                    f"reference-{reference.reference_index}"
                    if reference.reference_index is not None
                    else "original"
                )
                try:
                    data = await asyncio.to_thread(image_studio.read_image, row.id, variant)
                except (OSError, ValueError) as exc:
                    raise HTTPException(404, "A saved reference is no longer available.") from exc
                encoded_references.append(base64.b64encode(data).decode())
        try:
            references = await asyncio.to_thread(
                klein_image.normalize_references, encoded_references
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    from app.services.images.klein_image import MODEL as KLEIN

    if body.model == KLEIN and any(
        value is not None
        for value in (
            body.source_image,
            body.source_generation_id,
            body.mask_image,
            body.mask_generation_id,
        )
    ):
        raise HTTPException(422, "Use Klein's numbered references for image editing.")
    strength = body.strength
    if "strength" not in body.model_fields_set and (
        body.mask_image is not None or body.mask_generation_id is not None
    ):
        strength = 1.0
    source = None
    working = None
    if body.source_image is not None and body.source_generation_id is not None:
        raise HTTPException(422, "Choose one source image.")
    encoded = body.source_image
    if body.source_generation_id is not None:
        row = await db.get(ImageGeneration, body.source_generation_id)
        if row is None:
            raise HTTPException(404, "The source generation is no longer available.")
        try:
            encoded = base64.b64encode(
                await asyncio.to_thread(image_studio.read_image, row.id, body.source_variant)
            ).decode()
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "The source image is no longer available.") from exc
    mask = None
    mask_encoded = body.mask_image
    if body.mask_image is not None and body.mask_generation_id is not None:
        raise HTTPException(422, "Choose one edit mask.")
    if body.mask_generation_id is not None:
        row = await db.get(ImageGeneration, body.mask_generation_id)
        if row is None:
            raise HTTPException(404, "The saved edit mask is no longer available.")
        try:
            mask_encoded = base64.b64encode(
                await asyncio.to_thread(image_studio.read_image, row.id, "mask")
            ).decode()
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "The saved edit mask is no longer available.") from exc
    if mask_encoded is not None and encoded is None:
        raise HTTPException(422, "Choose a source image before painting an edit mask.")
    if encoded is not None:
        try:
            image_input.validate_strength(strength, options["steps"])
            working = await asyncio.to_thread(
                image_input.normalize, encoded, mask_encoded, (options["width"], options["height"])
            )
            source, mask = working.source, working.mask
            encoded = base64.b64encode(source).decode()
            mask_encoded = base64.b64encode(mask).decode() if mask is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    async def stream():
        queue = asyncio.Queue(maxsize=4)

        def progress(event):
            if event.get("event") not in {"status", "progress"}:
                return
            # Only progress is lossy. Terminal events use awaited puts below.
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)

        async def produce():
            started = time.monotonic()
            try:
                from app.services.inference.model_prefs import resolve_task_model

                chat_model = await resolve_task_model("chat")
                result = await image_gen.generate(
                    body.prompt.strip(),
                    model=body.model,
                    seed=body.seed,
                    options=options,
                    **({"image": encoded, "strength": strength} if source is not None else {}),
                    **({"mask": mask_encoded} if mask is not None else {}),
                    **({"working": working} if working is not None else {}),
                    **(
                        {"references": [base64.b64encode(data).decode() for data in references]}
                        if references
                        else {}
                    ),
                    on_progress=progress,
                    chat_model=chat_model,
                )
                saved = await image_studio.save(
                    body.prompt.strip(),
                    body.model,
                    {
                        **options,
                        "backend": image_gen.backend_id(body.model),
                        **(
                            {"mode": "references", "reference_count": len(references)}
                            if references
                            else {}
                        ),
                        **(
                            {"model_digest": result["model_digest"]}
                            if result.get("model_digest")
                            else {}
                        ),
                        **(
                            {
                                "mode": "inpaint" if mask is not None else "img2img",
                                "strength": strength,
                            }
                            if source is not None
                            else {}
                        ),
                    },
                    result,
                    time.monotonic() - started,
                    **({"source": source} if source is not None else {}),
                    **({"mask": mask} if mask is not None else {}),
                    **({"references": references} if references else {}),
                )
                await queue.put({"event": "completed", "generation": saved})
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Direct image generation failed")
                await queue.put(
                    {"event": "error", "message": "Image generation failed. Please try again."}
                )
            finally:
                # Cancellation need not drain a client that has disconnected.
                if not asyncio.current_task().cancelling():
                    await queue.put(None)

        task = asyncio.create_task(produce())
        try:
            yield json.dumps({"event": "status", "message": "Preparing image generation"}) + "\n"
            while (event := await queue.get()) is not None:
                # Never send in-memory image bytes: completed results have durable URLs.
                if event.get("event") in {"status", "progress", "completed", "error"}:
                    yield json.dumps(event) + "\n"
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )

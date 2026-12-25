"""Durable direct image generations: PostgreSQL metadata and atomic image files."""

import asyncio
import base64
import io
import shutil
from uuid import UUID, uuid4

from PIL import Image

from app.core.times import iso
from app.config import settings
from app.db.models import ImageGeneration, LensImage
from app.db.session import async_session_factory


def directory(ident):
    return settings.get_data_dir() / "image-generations" / str(UUID(str(ident)))


def read_image(ident, variant="enhanced"):
    if variant not in {
        "original",
        "enhanced",
        "thumbnail",
        "source",
        "mask",
        "reference-1",
        "reference-2",
        "reference-3",
    }:
        raise ValueError("Unknown image version.")
    path = directory(ident) / ("thumbnail.webp" if variant == "thumbnail" else variant + ".png")
    data = path.read_bytes()
    if len(data) > 20 * 1024**2:
        raise ValueError("Image exceeds the supported size.")
    return data


def item(row):
    ident = str(row.id)
    return {
        "id": ident,
        "prompt": row.prompt,
        "model": row.model,
        "seed": row.seed,
        "parameters": row.parameters,
        "width": row.width,
        "height": row.height,
        "elapsed_seconds": row.elapsed_seconds,
        "created_at": iso(row.created_at),
        "image_url": f"/api/images/generations/{ident}/image",
        "original_url": f"/api/images/generations/{ident}/image?variant=original",
        "source_url": f"/api/images/generations/{ident}/image?variant=source"
        if row.parameters.get("mode") in {"img2img", "inpaint"}
        else None,
        "mask_url": f"/api/images/generations/{ident}/image?variant=mask"
        if row.parameters.get("mode") == "inpaint"
        else None,
        "reference_urls": [
            f"/api/images/generations/{ident}/image?variant=reference-{index + 1}"
            for index in range(min(3, row.parameters.get("reference_count", 0)))
        ],
        "thumbnail_url": f"/api/images/generations/{ident}/image?variant=thumbnail",
    }


def _write(folder, result, source=None, mask=None, references=None):
    for index, data in enumerate(references or []):
        (folder / f"reference-{index + 1}.png").write_bytes(data)
    if mask is not None:
        (folder / "mask.png").write_bytes(mask)
    if source is not None:
        (folder / "source.png").write_bytes(source)
    original = (
        base64.b64decode(result["original_data"], validate=True)
        if result.get("original_data")
        else result["image"]
    )
    for name, data in (("original", original), ("enhanced", result["image"])):
        if not data or len(data) > 20 * 1024**2:
            raise ValueError("Invalid image output.")
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        (folder / (name + ".png")).write_bytes(data)
    with Image.open(io.BytesIO(result["image"])) as image:
        image.thumbnail((480, 480))
        image.convert("RGB").save(folder / "thumbnail.webp", "WEBP", quality=85)


async def save(
    prompt, model, parameters, result, elapsed, *, source=None, mask=None, references=None
):
    ident = uuid4()
    folder = directory(ident)
    staging = folder.with_name("." + str(ident) + ".part")
    staging.mkdir(parents=True)
    commit_started = False
    committed = False
    try:
        writing = asyncio.create_task(
            asyncio.to_thread(_write, staging, result, source, mask, references)
        )
        try:
            await asyncio.shield(writing)
        except asyncio.CancelledError:
            # Let the bounded file write finish before removing its staging directory.
            await writing
            raise
        staging.replace(folder)
        async with async_session_factory() as db:
            row = ImageGeneration(
                id=ident,
                prompt=prompt,
                model=model,
                seed=result["seed"],
                parameters=parameters,
                width=result["width"],
                height=result["height"],
                elapsed_seconds=elapsed,
            )
            db.add(row)
            await db.flush()
            record = item(row)
            db.add(
                LensImage(generation_id=ident, thumbnail=(folder / "thumbnail.webp").read_bytes())
            )
            # Once COMMIT starts its outcome may be ambiguous after transport loss.
            # Shield it from request cancellation and retain files on uncertain outcomes.
            commit_started = True
            committing = asyncio.create_task(db.commit())
            try:
                await asyncio.shield(committing)
            except asyncio.CancelledError:
                try:
                    await committing
                    committed = True
                finally:
                    raise
            committed = True
            return record
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        if not committed and not commit_started:
            shutil.rmtree(folder, ignore_errors=True)
        raise


async def delete(ident):
    """Delete metadata first; a failed/uncertain commit never removes source files.

    Idempotent retries also remove files left by an earlier cancelled cleanup.
    """
    from sqlalchemy import delete as sql_delete

    async def remove():
        async with async_session_factory() as db:
            await db.execute(sql_delete(ImageGeneration).where(ImageGeneration.id == ident))
            await db.commit()
        try:
            await asyncio.to_thread(shutil.rmtree, directory(ident))
        except FileNotFoundError:
            pass

    deleting = asyncio.create_task(remove())
    try:
        await asyncio.shield(deleting)
    except asyncio.CancelledError:
        await deleting
        raise

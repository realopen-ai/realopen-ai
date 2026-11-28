"""Durable direct image generations: PostgreSQL metadata and atomic image files."""

import asyncio
import base64
import io
import shutil
from uuid import UUID, uuid4

from PIL import Image

from app.config import settings
from app.db.models import ImageGeneration, LensImage
from app.db.session import async_session_factory


def directory(ident):
    return settings.get_data_dir() / "image-generations" / str(UUID(str(ident)))


def read_image(ident, variant="enhanced"):
    if variant not in {"original", "enhanced", "thumbnail", "source", "mask"}:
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
        "created_at": row.created_at.isoformat(),
        "image_url": f"/api/images/generations/{ident}/image",
        "original_url": f"/api/images/generations/{ident}/image?variant=original",
        "source_url": f"/api/images/generations/{ident}/image?variant=source"
        if row.parameters.get("mode") in {"img2img", "inpaint"}
        else None,
        "mask_url": f"/api/images/generations/{ident}/image?variant=mask"
        if row.parameters.get("mode") == "inpaint"
        else None,
        "thumbnail_url": f"/api/images/generations/{ident}/image?variant=thumbnail",
    }


def _write(folder, result, source=None, mask=None):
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


async def save(prompt, model, parameters, result, elapsed, *, source=None, mask=None):
    ident = uuid4()
    folder = directory(ident)
    staging = folder.with_name("." + str(ident) + ".part")
    staging.mkdir(parents=True)
    try:
        writing = asyncio.create_task(asyncio.to_thread(_write, staging, result, source, mask))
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
            await db.commit()
            return record
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
        raise

"""Bounded image decoding shared by public APIs, tools and isolated workers."""

import base64
import io
import math

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 20 * 1024**2


def prepare(encoded: str, size: tuple[int, int] | None = None) -> bytes:
    if not isinstance(encoded, str) or not encoded or len(encoded) > 28_000_000:
        raise ValueError("Choose a source image under 20 MiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data or len(data) > MAX_BYTES:
            raise ValueError
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 8192:
                raise ValueError
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError
            image = ImageOps.exif_transpose(image).convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            image = Image.alpha_composite(background, image).convert("RGB")
            if size:
                image = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, "PNG")
            if output.tell() > MAX_BYTES:
                raise ValueError
            return output.getvalue()
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("Choose a still image under 20 MiB and 16 megapixels.") from exc


def validate_strength(strength, steps):
    if (
        type(strength) not in (float, int)
        or not math.isfinite(strength)
        or not 0.1 <= strength <= 1
    ):
        raise ValueError("Change strength must be between 0.1 and 1.")
    if int(steps * strength) < 1:
        raise ValueError(
            "Increase strength or steps so img2img performs at least one denoising step."
        )
    return float(strength)


def prepare_mask(encoded: str, source: bytes, size: tuple[int, int] | None = None) -> bytes:
    """White edits, black preserves. Source and mask share oriented coordinates."""
    if not isinstance(encoded, str) or not encoded or len(encoded) > 28_000_000:
        raise ValueError("Choose a mask under 20 MiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data or len(data) > MAX_BYTES:
            raise ValueError
        with Image.open(io.BytesIO(source)) as original, Image.open(io.BytesIO(data)) as image:
            if image.size != original.size or getattr(image, "n_frames", 1) != 1:
                raise ValueError("The mask must match the source image dimensions.")
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "black")
            mask = Image.alpha_composite(background, rgba).convert("L")
            if size:
                mask = ImageOps.fit(mask, size, method=Image.Resampling.NEAREST)
            mask = mask.point(lambda value: 255 if value >= 128 else 0)
            if mask.getbbox() is None:
                raise ValueError("Paint the area you want to change before generating.")
            stream = io.BytesIO()
            mask.save(stream, "PNG")
            if stream.tell() > MAX_BYTES:
                raise ValueError
            return stream.getvalue()
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(
            str(exc)
            if isinstance(exc, ValueError) and str(exc)
            else "Choose a valid black-and-white mask matching the source image."
        ) from exc


def verify_preserved(source_encoded, mask_encoded, generated, size):
    """Fail closed if a host ignores the mask or runs incompatible worker code."""
    from PIL import ImageChops

    source_bytes = prepare(source_encoded)
    source = prepare(source_encoded, size)
    mask = prepare_mask(mask_encoded, source_bytes, size)
    with (
        Image.open(io.BytesIO(source)) as original,
        Image.open(io.BytesIO(mask)) as selection,
        Image.open(io.BytesIO(generated)) as output,
    ):
        if output.size != size:
            raise RuntimeError(
                "The image runtime returned an unexpected resolution. Restart RealOpen-AI and retry."
            )
        difference = ImageChops.difference(original.convert("RGB"), output.convert("RGB"))
        outside = Image.composite(Image.new("RGB", size), difference, selection)
        if outside.getbbox() is not None:
            raise RuntimeError(
                "The image runtime did not preserve the unpainted area. This result was not saved. Restart RealOpen-AI and retry with your source and mask."
            )

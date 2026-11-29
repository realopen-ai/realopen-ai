"""Bounded, oriented working images shared by API, host and verification."""

import base64
from dataclasses import dataclass
import io
import math

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 20 * 1024**2


def _decode(encoded, label):
    if not isinstance(encoded, str) or not encoded or len(encoded) > 28_000_000:
        raise ValueError(f"Choose a {label} under 20 MiB.")
    data = base64.b64decode(encoded, validate=True)
    if not data or len(data) > MAX_BYTES:
        raise ValueError(f"Choose a {label} under 20 MiB.")
    with Image.open(io.BytesIO(data)) as image:
        if (
            image.width * image.height > 16_000_000
            or max(image.size) > 8192
            or getattr(image, "n_frames", 1) != 1
        ):
            raise ValueError("Choose a still image under 20 MiB and 16 megapixels.")
        canonical_raw = data if not image.getexif() else b""
        oriented = ImageOps.exif_transpose(image)
        oriented.load()
        return oriented.copy(), canonical_raw


def _png(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    if stream.tell() > MAX_BYTES:
        raise ValueError("The normalized image exceeds 20 MiB.")
    return stream.getvalue()


def _source(image, size=None):
    rgba = image.convert("RGBA")
    result = Image.alpha_composite(Image.new("RGBA", image.size, "white"), rgba).convert("RGB")
    return (
        ImageOps.fit(result, size, method=Image.Resampling.LANCZOS)
        if size and result.size != size
        else result
    )


def _mask(encoded, source_size, size=None):
    image, _ = _decode(encoded, "mask")
    if image.size not in (source_size, size):
        raise ValueError("The mask must match the source image dimensions or working canvas.")
    rgba = image.convert("RGBA")
    mask = Image.alpha_composite(Image.new("RGBA", image.size, "black"), rgba).convert("L")
    if size and mask.size != size:
        mask = ImageOps.fit(mask, size, method=Image.Resampling.NEAREST)
    mask = mask.point(lambda value: 255 if value >= 128 else 0)
    if mask.getbbox() is None:
        raise ValueError("Paint the area you want to change before generating.")
    return mask


@dataclass(frozen=True)
class WorkingImages:
    """Internal validated bytes; never accepted as a client normalization flag."""

    source: bytes
    mask: bytes | None = None


def normalize(encoded, mask_encoded, size):
    """Decode each input once and apply a single common working crop."""
    try:
        image, raw = _decode(encoded, "source image")
        mask = _mask(mask_encoded, image.size, size) if mask_encoded is not None else None
        canonical = (
            image.mode == "RGB"
            and image.size == size
            and raw.startswith(b"\x89PNG\r\n\x1a\n")
            and not image.getexif()
            and "transparency" not in image.info
        )
        source = raw if canonical else _png(_source(image, size))
        return WorkingImages(source, _png(mask) if mask is not None else None)
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError(str(exc) or "Choose a valid still image and matching mask.") from exc


def prepare(encoded: str, size: tuple[int, int] | None = None) -> bytes:
    try:
        image, raw = _decode(encoded, "source image")
        if (
            image.mode == "RGB"
            and (size is None or image.size == size)
            and raw.startswith(b"\x89PNG\r\n\x1a\n")
            and not image.getexif()
            and "transparency" not in image.info
        ):
            return raw
        return _png(_source(image, size))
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
    try:
        with Image.open(io.BytesIO(source)) as original:
            source_size = ImageOps.exif_transpose(original).size
        return _png(_mask(encoded, source_size, size))
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(
            str(exc) or "Choose a valid black-and-white mask matching the source image."
        ) from exc


def _verify_image(working, output, size):
    from PIL import ImageChops

    with (
        Image.open(io.BytesIO(working.source)) as original,
        Image.open(io.BytesIO(working.mask)) as selection,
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
        inside = Image.composite(difference, Image.new("RGB", size), selection)
        if inside.getbbox() is None:
            raise RuntimeError(
                "The selected area was unchanged. This result was not saved. Try a higher change strength or a different description."
            )


def verify_working(working, generated, size):
    """Exact outside preservation plus explicit detection of unchanged edits."""
    with Image.open(io.BytesIO(generated)) as output:
        _verify_image(working, output, size)


def verify_preserved(source_encoded, mask_encoded, generated, size):
    verify_working(normalize(source_encoded, mask_encoded, size), generated, size)


def validate_output(result, size, seed, scale, working=None):
    """Check decoded outputs and worker metadata before durable publication."""
    actual_seed = result.get("seed")
    if (
        type(actual_seed) is not int
        or not 0 <= actual_seed <= 2**32 - 1
        or (seed is not None and seed != actual_seed)
    ):
        raise RuntimeError("The image runtime returned an invalid seed.")

    def decoded(value, expected, verify=False):
        try:
            if not isinstance(value, str) or len(value) > 28_000_000:
                raise ValueError
            data = base64.b64decode(value, validate=True)
            if not data or len(data) > MAX_BYTES:
                raise ValueError
            with Image.open(io.BytesIO(data)) as image:
                if (
                    image.format != "PNG"
                    or image.mode != "RGB"
                    or "transparency" in image.info
                    or image.size != expected
                ):
                    raise ValueError
                image.load()
                if verify and working is not None and working.mask is not None:
                    _verify_image(working, image, size)
            return data
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError(
                "The image runtime returned invalid image dimensions or bytes."
            ) from exc

    expected = (size[0] * scale, size[1] * scale)
    if any(
        type(result.get(key)) is not int or result[key] != expected[i]
        for i, key in enumerate(("width", "height"))
    ):
        raise RuntimeError("The image runtime returned inconsistent dimensions.")
    original_encoded = result.get("original_data")
    same_original = not original_encoded or original_encoded == result.get("image")
    image = decoded(result.get("image", ""), expected, verify=same_original)
    original = decoded(original_encoded, size, verify=True) if not same_original else image
    if scale != 1 and not result.get("original_data"):
        raise RuntimeError("The image runtime did not retain the original image.")
    for i, key in enumerate(("original_width", "original_height")):
        if key in result and (type(result[key]) is not int or result[key] != size[i]):
            raise RuntimeError("The image runtime returned inconsistent original dimensions.")
    return image, original


def full_selection(data):
    with Image.open(io.BytesIO(data)) as mask:
        return mask.convert("L").getextrema() == (255, 255)

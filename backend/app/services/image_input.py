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

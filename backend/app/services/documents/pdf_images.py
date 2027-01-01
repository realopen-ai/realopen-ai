"""Pictures of a PDF that are worth describing, whatever their color format."""

from __future__ import annotations

import hashlib
import io
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Iterator, NamedTuple

from PIL import Image

from app.services.documents.pdfium import area, each_page, shown_pictures

if TYPE_CHECKING:
    import pypdfium2  # with the first PDF, to start with less memory

logger = logging.getLogger(__name__)

# Smaller pictures are bullets, icons and lines. In points, 72 to an inch.
_MIN_SIDE = 36
_MIN_PIXELS = 32
MAX_PICTURES = 200
# Scans and backgrounds only count when their page has no text.
MAX_FULL_PAGES = 50


def is_empty(data: bytes) -> bool:
    """True for a plain surface or an empty frame, which has nothing to describe."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            small = image.convert("RGBA")
    except Exception:
        return False  # left to the steps that follow
    white = Image.new("RGBA", small.size, "white")
    gray = Image.alpha_composite(white, small).convert("L").resize((128, 128), Image.BOX)
    # The border does not count. Thin lines are pale at this size, but still there.
    counts = gray.crop((13, 13, 115, 115)).histogram()
    usual = counts.index(max(counts))
    different = sum(n for level, n in enumerate(counts) if abs(level - usual) > 8)
    return different <= 10


class Picture(NamedTuple):
    page_number: int
    data: bytes
    format: str
    fills_page: bool


def stored_jpeg(picture: pypdfium2.PdfImage) -> bytes | None:
    """The picture as its file holds it, when any program can show it like that."""
    if picture.get_filters() != ["DCTDecode"]:
        return None
    data = bytes(picture.get_data())
    with Image.open(io.BytesIO(data)) as image:
        return data if image.mode in ("L", "RGB") else None


def _is_see_through(picture: pypdfium2.PdfImage) -> bool:
    """PDFium does not tell which pictures have a mask, but draws them with it."""
    image = picture.get_bitmap(render=True).to_pil()  # at the size of the page
    if image.mode != "RGBA" or min(image.size) < 8:
        return False
    # The edge of any picture is soft.
    inside = image.getchannel("A").crop((2, 2, image.width - 2, image.height - 2))
    return inside.getextrema()[0] < 250


def _read(picture: pypdfium2.PdfImage) -> tuple[bytes, str]:
    """The picture as JPEG or PNG, with see-through parts on white."""
    import pypdfium2.raw as raw

    details = picture.get_metadata()
    if details.colorspace == raw.FPDF_COLORSPACE_UNKNOWN and details.bits_per_pixel == 1:
        raise ValueError("a mask, not a picture")
    see_through = _is_see_through(picture)
    if not see_through and (data := stored_jpeg(picture)):
        return data, "JPEG"
    image = picture.get_bitmap(render=see_through, scale_to_original=True).to_pil()
    if image.mode in ("RGBA", "LA", "RGBX"):
        image = image.convert("RGBA")
        white = Image.new("RGB", image.size, "white")
        white.paste(image, mask=image.getchannel("A"))
        image = white
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue(), "PNG"


def pdf_pictures(source: bytes | Path) -> Iterator[Picture]:
    """Each picture once, on the first page that shows it."""
    seen_stored: set[bytes] = set()
    seen: set[str] = set()
    pictures = full_pages = 0
    for number, page in enumerate(each_page(source), 1):
        try:
            shown = shown_pictures(page)
            whole = area(page.get_cropbox())
        except Exception as error:
            logger.warning("pictures of PDF page %d skipped: %s", number, error)
            continue
        for item in shown:
            left, bottom, right, top = item.box
            if (
                min(right - left, top - bottom) < _MIN_SIDE
                or min(item.image.get_px_size()) < _MIN_PIXELS
            ):
                continue
            fills_page = area(item.box) >= 0.8 * whole
            if fills_page and full_pages >= MAX_FULL_PAGES:
                continue
            try:
                # Without decoding it: a logo can stand on every page.
                stored = hashlib.sha256(item.image.get_data()).digest()
                if stored in seen_stored:
                    continue
                seen_stored.add(stored)
                data, kind = _read(item.image)
            except Exception as error:
                logger.warning("a picture on PDF page %d skipped: %s", number, error)
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            full_pages += fills_page
            pictures += not fills_page
            yield Picture(number, data, kind, fills_page)
            if pictures >= MAX_PICTURES:
                logger.warning("only the first %d pictures of a PDF are read", MAX_PICTURES)
                return

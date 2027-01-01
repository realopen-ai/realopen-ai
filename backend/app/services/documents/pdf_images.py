"""Pictures of a PDF that are worth describing, whatever their color format."""

from __future__ import annotations

import hashlib
import io
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Iterator, NamedTuple

from PIL import Image

if TYPE_CHECKING:
    import fitz  # with the first PDF, to start with less memory

logger = logging.getLogger(__name__)

# Smaller pictures are bullets, icons and lines. In points, 72 to an inch.
_MIN_SIDE = 36
_MIN_PIXELS = 32
MAX_PICTURES = 200
# Scans and backgrounds only count when their page has no text.
MAX_FULL_PAGES = 50


# MuPDF keeps what it has read until the file is closed.
_PAGES_AT_ONCE = 25


def open_pdf(source: bytes | Path) -> fitz.Document:
    """A PDF from memory, or from disk: a large one is then read piece by piece."""
    import fitz

    if isinstance(source, Path):
        return fitz.open(str(source), filetype="pdf")
    return fitz.open(stream=source, filetype="pdf")


def each_page(source: bytes | Path) -> Iterator[fitz.Page]:
    """The pages of a PDF, without holding a whole scanned book in memory."""
    import fitz

    start, count = 0, 1
    while start < count:
        with open_pdf(source) as document:
            count = document.page_count
            for number in range(start, min(start + _PAGES_AT_ONCE, count)):
                yield document[number]
        fitz.TOOLS.store_shrink(100)
        start += _PAGES_AT_ONCE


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


def shown_pictures(page: fitz.Page, images: list) -> list[dict]:
    """The pictures on a page with their places and numbers."""
    if len(images) == 1:
        # Asking for the numbers decodes every picture, which is slow for scans.
        found = page.get_image_info()
        if all((item["width"], item["height"]) == images[0][2:4] for item in found):
            return [{**item, "xref": images[0][0]} for item in found]
    return page.get_image_info(xrefs=True)


class Picture(NamedTuple):
    page_number: int
    data: bytes
    format: str
    fills_page: bool


def _read(document: fitz.Document, xref: int, mask: int) -> tuple[bytes, str]:
    """The picture as JPEG or PNG, with see-through parts on white."""
    import fitz

    if not mask:
        stored = document.extract_image(xref)
        if stored.get("ext") == "jpeg" and stored.get("colorspace") in (1, 3):
            return stored["image"], "JPEG"
    pixels = fitz.Pixmap(document, xref)
    if pixels.colorspace is None:
        raise ValueError("a mask, not a picture")
    if pixels.colorspace.n != 3:
        pixels = fitz.Pixmap(fitz.csRGB, pixels)
    if mask:
        pixels = fitz.Pixmap(fitz.Pixmap(pixels, 0), fitz.Pixmap(document, mask))
    image = Image.open(io.BytesIO(pixels.tobytes("png")))
    if image.mode == "RGBA":
        white = Image.new("RGB", image.size, "white")
        white.paste(image, mask=image.getchannel("A"))
        image = white
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue(), "PNG"


def pdf_pictures(source: bytes | Path) -> Iterator[Picture]:
    """Each picture once, on the first page that shows it."""
    import fitz

    seen_xrefs: set[int] = set()
    seen: set[str] = set()
    pictures = full_pages = 0
    for page in each_page(source):
        document = page.parent
        try:
            images = page.get_images(full=True)
            masks = {image[0]: image[1] for image in images}
            shown = shown_pictures(page, images) if images else []
        except Exception as error:
            logger.warning("pictures of PDF page %d skipped: %s", page.number + 1, error)
            continue
        for item in shown:
            xref, box = item["xref"], fitz.Rect(item["bbox"]) & page.rect
            if (
                not xref
                or xref in seen_xrefs
                or min(box.width, box.height) < _MIN_SIDE
                or min(item["width"], item["height"]) < _MIN_PIXELS
            ):
                continue
            fills_page = abs(box) >= 0.8 * abs(page.rect)
            if fills_page and full_pages >= MAX_FULL_PAGES:
                continue
            seen_xrefs.add(xref)
            try:
                data, kind = _read(document, xref, masks.get(xref, 0))
            except Exception as error:
                logger.warning("a picture on PDF page %d skipped: %s", page.number + 1, error)
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            full_pages += fills_page
            pictures += not fills_page
            yield Picture(page.number + 1, data, kind, fills_page)
            if pictures >= MAX_PICTURES:
                logger.warning("only the first %d pictures of a PDF are read", MAX_PICTURES)
                return

"""Pictures of a PDF that are worth describing, whatever their color format."""

import hashlib
import io
import logging
from typing import Iterator, NamedTuple

import fitz
from PIL import Image

logger = logging.getLogger(__name__)

# Smaller pictures are bullets, icons and lines. In points, 72 to an inch.
_MIN_SIDE = 36
_MIN_PIXELS = 32
MAX_PICTURES = 200
# Scans and backgrounds only count when their page has no text.
MAX_FULL_PAGES = 50


class Picture(NamedTuple):
    page_number: int
    data: bytes
    format: str
    fills_page: bool


def _read(document: fitz.Document, xref: int, mask: int) -> tuple[bytes, str]:
    """The picture as JPEG or PNG, with see-through parts on white."""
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


def pdf_pictures(buf: bytes) -> Iterator[Picture]:
    """Each picture once, on the first page that shows it."""
    seen_xrefs: set[int] = set()
    seen: set[str] = set()
    pictures = full_pages = 0
    with fitz.open(stream=buf, filetype="pdf") as document:
        for page in document:
            try:
                masks = {image[0]: image[1] for image in page.get_images(full=True)}
                shown = page.get_image_info(xrefs=True)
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

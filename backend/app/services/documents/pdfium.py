"""What PDFium tells about the pages of a PDF, for the app and its converter.

This file only needs PDFium: the converter loads it in a program of its own.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, NamedTuple

if TYPE_CHECKING:
    import pypdfium2  # with the first PDF, to start with less memory
    from PIL import Image

# PDFium must not run in two threads at once.
LOCK = threading.RLock()

Box = tuple[float, float, float, float]  # left, bottom, right, top


class Shown(NamedTuple):
    """A picture on a page. Its matrix places it, its box is the part that is seen."""

    image: pypdfium2.PdfImage
    matrix: pypdfium2.PdfMatrix
    box: Box

    @property
    def dots_per_inch(self) -> float:
        side = (self.matrix.a**2 + self.matrix.b**2) ** 0.5
        return self.image.get_px_size()[0] / max(side, 0.1) * 72


def area(box: Box) -> float:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


@contextmanager
def open_pdf(source: bytes | Path, forms: bool = False) -> Iterator[pypdfium2.PdfDocument]:
    """A PDF from memory, or from disk: a large one is then read piece by piece.

    *forms* also draws what was typed into form fields.
    """
    import pypdfium2

    with LOCK:
        document = pypdfium2.PdfDocument(source)
        try:
            if forms:
                document.init_forms()
            yield document
        finally:
            document.close()


def is_locked(error: Exception) -> bool:
    """Whether PDFium refused a file because of its password."""
    import pypdfium2.raw as raw

    return getattr(error, "err_code", None) == raw.FPDF_ERR_PASSWORD


def each_page(source: bytes | Path, at_once: int = 25) -> Iterator[pypdfium2.PdfPage]:
    """The pages of a PDF, without holding a whole scanned book in memory.

    PDFium keeps what it has read until the file is closed.
    """
    start, count = 0, 1
    while start < count:
        with open_pdf(source) as document:
            count = len(document)
            for number in range(start, min(start + at_once, count)):
                page = document[number]
                try:
                    yield page
                finally:
                    page.close()
        start += at_once


def _matrix(read: Any, item: Any) -> pypdfium2.PdfMatrix:
    import pypdfium2
    import pypdfium2.raw as raw

    values = raw.FS_MATRIX()
    read(item, values)
    return pypdfium2.PdfMatrix(*(getattr(values, name) for name in "abcdef"))


def shown_pictures(page: pypdfium2.PdfPage) -> list[Shown]:
    """The pictures of a page, also those inside groups."""
    import pypdfium2
    import pypdfium2.raw as raw

    left, bottom, right, top = page.get_cropbox()
    found: list[Shown] = []

    def look(items: Iterator[Any], outer: pypdfium2.PdfMatrix, depth: int) -> None:
        for item in items:
            kind = raw.FPDFPageObj_GetType(item)
            if kind not in (raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_FORM):
                continue
            matrix = _matrix(raw.FPDFPageObj_GetMatrix, item).multiply(outer)
            if kind == raw.FPDF_PAGEOBJ_FORM:
                if depth < 15:
                    count = raw.FPDFFormObj_CountObjects(item)
                    inside = (raw.FPDFFormObj_GetObject(item, index) for index in range(count))
                    look(inside, matrix, depth + 1)
                continue
            a, b, c, d, e, f = matrix.get()
            across, up = (e, e + a, e + c, e + a + c), (f, f + b, f + d, f + b + d)
            box = (
                max(left, min(across)),
                max(bottom, min(up)),
                min(right, max(across)),
                min(top, max(up)),
            )
            found.append(Shown(pypdfium2.PdfImage(item, page=page, pdf=page.pdf), matrix, box))

    count = raw.FPDFPage_CountObjects(page)
    everything = (raw.FPDFPage_GetObject(page, index) for index in range(count))
    look(everything, pypdfium2.PdfMatrix(), 0)
    return found


def hidden_share(page: pypdfium2.PdfPage) -> float:
    """How much of the text is invisible, from 0 to 1, by looking at some of it."""
    import pypdfium2.raw as raw

    text = page.get_textpage()
    try:
        count, hidden, seen = text.count_chars(), 0, 0
        for index in range(0, count, max(1, count // 500)):
            item = raw.FPDFText_GetTextObject(text, index)
            if item:
                seen += 1
                mode = raw.FPDFTextObj_GetTextRenderMode(item)
                hidden += mode == raw.FPDF_TEXTRENDERMODE_INVISIBLE
        return hidden / seen if seen else 0
    finally:
        text.close()


def draw(page: pypdfium2.PdfPage, scale: float) -> Image.Image:
    """The page as a picture. At a scale of 1 it has 72 dots to an inch."""
    bitmap = page.render(scale=scale)
    try:
        return bitmap.to_pil().convert("RGB")
    finally:
        bitmap.close()

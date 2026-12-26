"""Read the text of PDF pages in reading order, with their tables."""

from __future__ import annotations

import ctypes
import io
import logging
import math
import re
import threading
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Tuple

logger = logging.getLogger(__name__)

Box = Tuple[float, float, float, float]  # left, top, right, bottom, from the page's top

# PDFium must not run in two threads at once.
_PDFIUM_LOCK = threading.Lock()

_ARABIC_RE = re.compile(r"[\u0620-\u064a\u0671-\u06d3]")
_ALEFS = "اأإآٱ"
# A longer cell is a page laid out with boxes, not a table.
_MAX_CELL = 600
# How many letters of a page are looked at to know which way its text runs.
_ANGLE_SAMPLES = 400
# How many pages are read before the file is opened again, to free memory.
_PAGES_AT_ONCE = 25


@dataclass
class _Char:
    text: str
    box: Optional[Box] = None  # None for the spaces and line ends PDFium adds


@dataclass
class _Table:
    box: Box
    rows: List[List[Optional[Box]]]


def _chars(page: Any, text_page: Any) -> List[_Char]:
    import pypdfium2.raw as raw

    left, _, _, top = page.get_mediabox()
    chars: List[_Char] = []
    sides = [ctypes.c_double() for _ in range(4)]
    for index in range(text_page.count_chars()):
        code = raw.FPDFText_GetUnicode(text_page, index)
        if code in (0, 0xFFFF) or 0xD800 <= code <= 0xDFFF:
            continue
        # PDFium's marks for a hyphen at the end of a line.
        text = "-" if code in (0x02, 0xFFFE) else chr(code)
        box = None
        if raw.FPDFText_IsGenerated(text_page, index) != 1 and raw.FPDFText_GetCharBox(
            text_page, index, *sides
        ):
            x0, x1, y0, y1 = (side.value for side in sides)
            if x1 > x0 or y1 > y0:
                box = (x0 - left, top - y1, x1 - left, top - y0)
        chars.append(_Char(text, box))
    return chars


def _with_form_values(document: Any, number: int) -> Any:
    """The page, with filled form fields and written notes made part of its text."""
    import pypdfium2.raw as raw

    page = document[number]
    if raw.FPDFPage_GetAnnotCount(page) > 0:
        if raw.FPDFPage_Flatten(page, raw.FLAT_NORMALDISPLAY) == raw.FLATTEN_SUCCESS:
            page.close()
            page = document[number]
    return page


def _text_page(page: Any) -> Any:
    """The page's text, with the lines in reading order.

    PDFium orders lines by how the page is shown. Text that then runs down the
    page, as on a page turned by mistake, would be read from the last line up.
    """
    import pypdfium2.raw as raw

    text_page = page.get_textpage()
    count = text_page.count_chars()
    directions: Counter = Counter()
    for index in range(0, count, max(1, count // _ANGLE_SAMPLES)):
        if raw.FPDFText_IsGenerated(text_page, index) != 1:
            angle = math.degrees(raw.FPDFText_GetCharAngle(text_page, index))
            directions[round(angle / 90) * 90 % 360] += 1
    if not directions:
        return text_page
    direction, _ = directions.most_common(1)[0]
    upright = -direction % 360
    if page.get_rotation() != (upright + 90) % 360:
        return text_page
    text_page.close()
    page.set_rotation(upright)
    return page.get_textpage()


def _has_drawings(page: Any) -> bool:
    """Whether anything is drawn on the page, such as the lines of a table."""
    import pypdfium2.raw as raw

    return any(True for _ in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH]))


def _order_arabic(chars: List[_Char]) -> List[_Char]:
    """Put the letters of each Arabic word in reading order, from right to left.

    Letters drawn as one shape, such as "لا", share one place. PDFium turns a
    word around letter by letter, so these come out reversed. When it does not
    turn the word, the word is reversed and the letters of a shape are not.
    """
    ordered: List[_Char] = []
    index = 0
    while index < len(chars):
        shapes: List[List[_Char]] = []
        while index < len(chars) and chars[index].box and _ARABIC_RE.match(chars[index].text):
            if shapes and shapes[-1][0].box == chars[index].box:
                shapes[-1].append(chars[index])
            else:
                shapes.append([chars[index]])
            index += 1
        if not shapes:
            ordered.append(chars[index])
            index += 1
            continue
        steps = [after[0].box[0] - before[0].box[0] for before, after in zip(shapes, shapes[1:])]
        if sum(step > 0 for step in steps) > sum(step < 0 for step in steps):
            shapes.reverse()
        else:
            shapes = [shape if _in_order(shape) else shape[::-1] for shape in shapes]
        ordered += [char for shape in shapes for char in shape]
    return ordered


def _in_order(shape: List[_Char]) -> bool:
    return len(shape) == 2 and shape[0].text == "ل" and shape[1].text in _ALEFS


def _holds(box: Box, char: _Char) -> bool:
    x = (char.box[0] + char.box[2]) / 2
    y = (char.box[1] + char.box[3]) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _table_lines(table: _Table, chars: List[_Char]) -> Optional[List[str]]:
    """The table as Markdown rows, or None when it does not hold all of its text."""
    cells: dict = {}
    current = None
    for char in chars:
        if char.box is None:
            if current is not None:
                cells[current] += " "
            continue
        if not _holds(table.box, char):
            current = None
            continue
        current = next(
            (
                (row, column)
                for row, boxes in enumerate(table.rows)
                for column, box in enumerate(boxes)
                if box and _holds(box, char)
            ),
            None,
        )
        if current is None:
            if char.text.strip():
                return None
            continue
        cells[current] = cells.get(current, "") + char.text
    texts = [
        [" ".join(cells.get((row, column), "").split()) for column in range(len(boxes))]
        for row, boxes in enumerate(table.rows)
    ]
    texts = [row for row in texts if any(row)]
    columns = [
        index
        for index in range(max(map(len, texts), default=0))
        if any(index < len(row) and row[index] for row in texts)
    ]
    if len(texts) < 2 or len(columns) < 2:
        return None
    if any(len(cell) > _MAX_CELL for row in texts for cell in row):
        return None
    everything = "".join(cell for row in texts for cell in row)
    letters = [letter for letter in everything if letter.isalpha()]
    if letters and sum(bool(_ARABIC_RE.match(letter)) for letter in letters) * 2 > len(letters):
        columns.reverse()
    lines = [
        "| "
        + " | ".join(
            row[index].replace("|", "\\|") if index < len(row) else "" for index in columns
        )
        + " |"
        for row in texts
    ]
    lines.insert(1, "| " + " | ".join("---" for _ in columns) + " |")
    return lines


def _page_text(chars: List[_Char], tables: List[_Table]) -> str:
    written = [(table, lines) for table in tables if (lines := _table_lines(table, chars))]
    done: set = set()
    parts: List[str] = []
    inside = False
    for char in chars:
        if char.box is None:
            if not inside:
                parts.append(char.text)
            continue
        found = next((i for i, (table, _) in enumerate(written) if _holds(table.box, char)), None)
        if found is None:
            if inside and char.text.strip():
                inside = False
                parts.append("\n")
            if not inside:
                parts.append(char.text)
            continue
        if found not in done:
            done.add(found)
            parts.append("\n" + "\n".join(written[found][1]) + "\n")
        inside = True
    text = "".join(parts).replace("\r", "")
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _find_tables(plumber_page: Any) -> List[_Table]:
    edges = len(plumber_page.lines) + len(plumber_page.rects)
    # Drawings made of thousands of lines take minutes and hold no table. The
    # letters of a turned page are placed as if it was not turned.
    if plumber_page.rotation or edges > 3000:
        return []
    # Some programs draw each cell as a shape, which is not counted as a rectangle.
    if edges < 3 and not 3 <= edges + len(plumber_page.curves) <= 3000:
        return []
    left, top = plumber_page.bbox[:2]

    def moved(box: Any) -> Box:
        return (box[0] - left, box[1] - top, box[2] - left, box[3] - top)

    return [
        _Table(
            moved(table.bbox), [[cell and moved(cell) for cell in row.cells] for row in table.rows]
        )
        for table in plumber_page.find_tables()
        if len(table.rows) > 1
    ]


def _open_for_tables(buf: bytes) -> Any:
    import pdfplumber

    try:
        return pdfplumber.open(io.BytesIO(buf))
    except Exception as error:
        logger.warning("PDF tables could not be read: %s", error)
        return None


_on_pages: ContextVar[Optional[Callable[[int, int], None]]] = ContextVar("on_pages", default=None)


@contextmanager
def watch_pages(callback: Callable[[int, int], None]):
    """Call *callback* with the pages read and their total, from the reading thread."""
    token = _on_pages.set(callback)
    try:
        yield
    finally:
        _on_pages.reset(token)


def pdf_pages(buf: bytes, limit: Optional[int] = None) -> List[str]:
    """The text of each page, or of the first *limit*. A page that cannot be read is empty."""
    import pypdfium2

    plumber = _open_for_tables(buf)
    searched = 0  # pages searched for tables since the file was opened
    document = None
    pages: List[str] = []
    on_pages = _on_pages.get()
    try:
        with _PDFIUM_LOCK:
            document = pypdfium2.PdfDocument(buf)
            count = min(len(document), limit or len(document))
        # One page at a time: the letters of a whole book, with their places,
        # take more memory than a small computer has.
        for number in range(count):
            chars, drawn = [], False
            # Both readers keep what they have read until the file is closed: a
            # scanned book of 1,000 pages would take gigabytes.
            if number and number % _PAGES_AT_ONCE == 0:
                with _PDFIUM_LOCK:
                    document.close()
                    document = pypdfium2.PdfDocument(buf)
            if plumber is not None and searched == _PAGES_AT_ONCE:
                plumber.close()
                plumber, searched = _open_for_tables(buf), 0
            with _PDFIUM_LOCK:
                try:
                    page = _with_form_values(document, number)
                    text_page = _text_page(page)
                    chars = _order_arabic(_chars(page, text_page))
                    drawn = _has_drawings(page)
                    text_page.close()
                    page.close()
                except Exception as error:
                    logger.warning("PDF page %d could not be read: %s", number + 1, error)
            tables: List[_Table] = []
            # Looking for tables is by far the slowest step.
            if plumber is not None and chars and drawn:
                searched += 1
                try:
                    plumber_page = plumber.pages[number]
                    tables = _find_tables(plumber_page)
                    plumber_page.close()
                except Exception as error:
                    logger.warning("tables of PDF page %d skipped: %s", number + 1, error)
            pages.append(_page_text(chars, tables))
            if on_pages is not None and len(pages) % 10 == 0:
                on_pages(len(pages), count)
    finally:
        if document is not None:
            with _PDFIUM_LOCK:
                document.close()
        if plumber is not None:
            plumber.close()
    return pages

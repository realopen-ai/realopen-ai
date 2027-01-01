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
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from app.services.documents.mixed_lines import (
    LTR,
    RTL,
    in_written_order,
    is_level,
    line_direction,
    same_line,
)

logger = logging.getLogger(__name__)

Box = Tuple[float, float, float, float]  # left, top, right, bottom, from the page's top

# PDFium must not run in two threads at once.
_PDFIUM_LOCK = threading.Lock()

_ARABIC_RE = re.compile(r"[\u0620-\u064a\u0671-\u06d3]")
_ALEFS = "اأإآٱ"
# "2025" and "Q1" can name a column, "13.066" and "40 EUR" cannot.
_NAME_WITH_NUMBER = re.compile(r"[^\W\d_]|(?:19|20)\d\d\b")
# A longer cell is a page laid out with boxes, not a table.
_MAX_CELL = 600
# Stands for a hyphen at the end of a line until the whole document is read.
_LINE_HYPHEN = "\x02"
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
# A number or date, letters with their vowel marks, or a single sign.
_WORD_PART = re.compile(
    r"\d+(?:[^\w\s]\d+)*"
    r"|[^\W\d_](?:[^\W\d_]|[\u0300-\u036f\u0610-\u061a\u064b-\u065f\u0670])*"
    r"|."
)
_SPLIT_WORD = re.compile(rf"([^\W\d_]+){_LINE_HYPHEN}(\s*)([^\W\d_]+)")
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
    header: Optional[List[str]] = None  # the column names, when it began on an earlier page


@dataclass
class _Unfinished:
    """The last table of a page, which can go on at the top of the next one."""

    columns: List[float]
    header: List[str]
    below: set  # the lines under it
    lines: set  # all lines of its page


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
        text = _LINE_HYPHEN if code in (0x02, 0xFFFE) else chr(code)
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


def _is_latin(text: str) -> bool:
    return text.isalpha() and text < "\u0250"


def _mixed_lines(chars: List[_Char]) -> List[bool]:
    """For each letter, whether its line holds both Arabic and Latin letters."""
    mixed: List[bool] = []
    line: List[_Char] = []
    for char in [*chars, _Char("\n")]:
        line.append(char)
        if char.box is None and char.text in "\r\n":
            both = any(_ARABIC_RE.match(c.text) for c in line) and any(
                _is_latin(c.text) for c in line
            )
            mixed += [both] * len(line)
            line = []
    return mixed[: len(chars)]


def _lines(chars: List[_Char]) -> List[Tuple[List[_Char], List[_Char]]]:
    """Each line with its end."""
    lines: List[Tuple[List[_Char], List[_Char]]] = [([], [])]
    for char in chars:
        if char.box is None and char.text in "\r\n":
            lines[-1][1].append(char)
        else:
            if lines[-1][1]:
                lines.append(([], []))
            lines[-1][0].append(char)
    return lines


def _order_mixed_lines(chars: List[_Char]) -> List[_Char]:
    """Put the lines with both Arabic and Latin words in the order they were written.

    With French on one side and Arabic on the other, PDFium ends the line inside
    the Arabic words. These pieces become one line again.
    """
    if not any(_ARABIC_RE.match(char.text) for char in chars):
        return chars
    boxes = [char.box for char in chars if char.box and char.text.strip()]
    if not boxes:
        return chars
    left, right = min(box[0] for box in boxes), max(box[2] for box in boxes)
    letters = [char.text for char in chars if char.text.isalpha()]
    arabic_letters = sum(bool(_ARABIC_RE.match(letter)) for letter in letters)
    sides_from = RTL if arabic_letters * 2 > len(letters) else LTR
    groups: List[Tuple[List[List[_Char]], List[_Char]]] = []
    for line, end in _lines(chars):
        if groups:
            pieces, _ = groups[-1]
            arabic = any(_ARABIC_RE.match(char.text) for char in [*pieces[-1], *line])
            if arabic and same_line(pieces, line):
                groups[-1] = ([*pieces, line], end)
                continue
        groups.append(([line], end))
    ordered: List[_Char] = []
    for pieces, end in groups:
        line = [char for piece in pieces for char in piece]
        tail = [line.pop()] if line and line[-1].text == _LINE_HYPHEN else []
        # A letter without a place can only stay where it is.
        placed = all(char.box or char.text.isspace() for char in line)
        if placed and (len(pieces) > 1 or any(_mixed_lines(line))) and is_level(line):
            base = line_direction(line, left, right)
            line = in_written_order(line, base, sides_from, lambda: _Char(" "))
        elif len(pieces) > 1:
            line = [char for piece in pieces for char in [*piece, _Char("\n")]][:-1]
        ordered += line + tail + end
    return ordered


def _order_cell_line(chars: List[_Char]) -> List[_Char]:
    """Put the words of a cell in the order of its own language.

    PDFium reads a whole line in one direction. In a row with French on one side
    and Arabic on the other, the cells of one of them then come out backwards.
    """
    arabic = any(_ARABIC_RE.match(char.text) for char in chars)
    if arabic == any(_is_latin(char.text) for char in chars):
        return chars  # both, where the line's direction counts, or only numbers
    words: List[List[_Char]] = [[]]
    for char in chars:
        if char.box is None or char.text.isspace():
            words.append([])
        else:
            words[-1].append(char)
    words = [
        _order_word(word, arabic) if any(char.text.isalpha() for char in word) else word
        for word in words
        if word
    ]
    words.sort(key=lambda word: min(char.box[0] for char in word), reverse=arabic)
    if arabic:  # numbers and signs next to each other still run to the right
        ordered: List[List[_Char]] = []
        others: List[List[_Char]] = []
        for word in words:
            if any(_ARABIC_RE.match(char.text) for char in word):
                ordered += [*reversed(others), word]
                others = []
            else:
                others.append(word)
        words = [*ordered, *reversed(others)]
    return [char for word in words for char in [*word, _Char(" ")]]


def _order_word(word: List[_Char], arabic: bool) -> List[_Char]:
    """Put the parts of "name/address:" where they stand, each with its own letters."""
    text = "".join(char.text for char in word)
    if len(text) != len(word):
        return word
    parts = [word[part.start() : part.end()] for part in _WORD_PART.finditer(text)]
    parts.sort(key=lambda part: min(char.box[0] for char in part), reverse=arabic)
    return [char for part in parts for char in part]


def _cell_texts(table: _Table, chars: List[_Char]) -> Optional[List[List[str]]]:
    """The text of each cell, or None when the cells do not hold all of the table's text."""
    cells: dict = {}
    current = None
    mixed = _mixed_lines(chars)
    line = 0
    for index, char in enumerate(chars):
        if char.box is None:
            line += char.text == "\n"
            if current is not None:
                cells[current].append((None, _Char(" ")))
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
        cells.setdefault(current, []).append((line if mixed[index] else None, char))

    def text(cell: List[Tuple[Optional[int], _Char]]) -> str:
        parts: List[_Char] = []
        number, waiting = None, []
        for at, char in [*cell, (-1, _Char(""))]:
            # A space belongs to the line around it.
            if at != number and not (char.box is None and waiting and at is None):
                parts += _order_cell_line(waiting)
                number, waiting = at, []
            (parts if number is None else waiting).append(char)
        return " ".join("".join(char.text for char in parts).split())

    texts = [
        [text(cells.get((row, column), [])) for column in range(len(boxes))]
        for row, boxes in enumerate(table.rows)
    ]
    return [row for row in texts if any(row)]


def _table_lines(table: _Table, chars: List[_Char]) -> Optional[List[str]]:
    """The table as Markdown rows, or None when it is not one."""
    texts = _cell_texts(table, chars)
    if texts is None:
        return None
    if table.header:
        texts.insert(0, table.header)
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


def _columns(table: _Table) -> List[float]:
    """Where the columns begin, and where the last one ends."""
    widest = max(table.rows, key=lambda row: sum(box is not None for box in row))
    return [box[0] for box in widest if box] + [table.box[2]]


def _has_header(rows: List[List[str]]) -> bool:
    """True when the first row names the columns that hold numbers below."""
    named = False
    for index, name in enumerate(rows[0]):
        below = [row[index] for row in rows[1:] if index < len(row) and row[index]]
        numbers = sum(any(char.isdigit() for char in cell) for cell in below)
        if not name or numbers * 2 <= len(below):
            continue
        if any(char.isdigit() for char in name) and not _NAME_WITH_NUMBER.match(name):
            return False  # a value, so this row is one of the others
        named = named or not name[0].isdigit()
    return named


def _line_keys(chars: List[_Char]) -> set:
    """The lines without their numbers: "Page 2 of 9" is the same line on every page."""
    lines = "".join(char.text for char in chars).splitlines()
    return {key for line in lines if (key := re.sub(r"[\W\d_]+", "", line).lower())}


def _middle(char: _Char) -> float:
    return (char.box[1] + char.box[3]) / 2


def _follow_tables(
    chars: List[_Char], tables: List[_Table], before: Optional[_Unfinished]
) -> Optional[_Unfinished]:
    """Give a table that began on the page before its column names.

    Returns the table of this page that can go on in its turn.
    """
    if not tables:
        return None
    lines = _line_keys(chars)

    def beside(below: bool, edge: float) -> set:
        """The lines above or below the edge of a table."""
        kept, inside = [], False
        for char in chars:
            if char.box is not None:
                inside = (_middle(char) > edge) if below else (_middle(char) < edge)
            if inside:
                kept.append(char)
            elif kept and kept[-1].text != "\n":
                kept.append(_Char("\n"))
        return _line_keys(kept)

    first = min(tables, key=lambda table: table.box[1])
    if before is not None:
        columns = _columns(first)
        if (
            len(columns) == len(before.columns)
            and all(abs(one - other) < 3 for one, other in zip(columns, before.columns))
            # Only what is repeated on each page stands between the two parts.
            and beside(False, first.box[1]) <= before.lines
            and before.below <= lines
            and (texts := _cell_texts(first, chars))
            and texts[0] != before.header
            and len(texts[0]) == len(before.header)
            and not (len(texts) > 1 and _has_header(texts))
        ):
            first.header = before.header
    last = max(tables, key=lambda table: table.box[3])
    header = last.header
    if header is None:
        texts = _cell_texts(last, chars)
        if not texts or len(texts) < 2 or not _has_header(texts):
            return None
        header = texts[0]
    return _Unfinished(_columns(last), header, beside(True, last.box[3]), lines)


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
    ]


def _open_for_tables(source: bytes | Path) -> Any:
    import pdfplumber

    try:
        return pdfplumber.open(source if isinstance(source, Path) else io.BytesIO(source))
    except Exception as error:
        logger.warning("PDF tables could not be read: %s", error)
        return None


_on_pages: ContextVar[Optional[Callable[[int, int], None]]] = ContextVar("on_pages", default=None)


@contextmanager
def watch_pages(callback: Optional[Callable[[int, int], None]]):
    """Call *callback* with the pages read and their total, from the reading thread."""
    token = _on_pages.set(callback)
    try:
        yield
    finally:
        _on_pages.reset(token)


def _join_split_words(pages: List[str]) -> List[str]:
    """Write "compu-tational" as one word when the document has it whole elsewhere.

    Other hyphens stay: "long-term" can stand at the end of a line as well.
    """
    if not any(_LINE_HYPHEN in page for page in pages):
        return pages
    words = Counter(word.lower() for page in pages for word in _WORD.findall(page))

    def written(match: re.Match) -> str:
        first, space, second = match.groups()
        whole, parted = (first + second).lower(), f"{first}-{second}".lower()
        if words[whole] > words[parted]:
            return first + second
        return f"{first}-{space}{second}"

    return [_SPLIT_WORD.sub(written, page).replace(_LINE_HYPHEN, "-") for page in pages]


def pdf_pages(source: bytes | Path, limit: Optional[int] = None) -> List[str]:
    """The text of each page, or of the first *limit*. A page that cannot be read is empty."""
    import pypdfium2

    plumber = _open_for_tables(source)
    searched = 0  # pages searched for tables since the file was opened
    document = None
    pages: List[str] = []
    unfinished: Optional[_Unfinished] = None
    on_pages = _on_pages.get()
    try:
        with _PDFIUM_LOCK:
            document = pypdfium2.PdfDocument(source)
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
                    document = pypdfium2.PdfDocument(source)
            if plumber is not None and searched == _PAGES_AT_ONCE:
                plumber.close()
                plumber, searched = _open_for_tables(source), 0
            with _PDFIUM_LOCK:
                try:
                    page = _with_form_values(document, number)
                    text_page = _text_page(page)
                    chars = _order_mixed_lines(_order_arabic(_chars(page, text_page)))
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
            unfinished = _follow_tables(chars, tables, unfinished)
            tables = [table for table in tables if len(table.rows) > 1 or table.header]
            pages.append(_page_text(chars, tables))
            if on_pages is not None and len(pages) % 10 == 0:
                on_pages(len(pages), count)
    finally:
        if document is not None:
            with _PDFIUM_LOCK:
                document.close()
        if plumber is not None:
            plumber.close()
    return _join_split_words(pages)

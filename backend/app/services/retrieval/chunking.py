"""Split a page into passages that can be understood on their own.

Passages are slices of the page, so their line numbers are the real ones. They
end between sentences or table rows, and a passage that starts inside a table
begins with its column names: a row of values alone says nothing. A passage from
the middle of a section begins with the headings above it, for the same reason.
"""

from bisect import bisect_left, bisect_right
import csv
import re
from collections import Counter
from typing import Iterator, List, NamedTuple, Optional, Tuple

_SENTENCE_END = re.compile(r"(?<=[.!?؟。])\s+|\n\s*\n\s*")
_LINE = re.compile(r"[^\n]+")
_RULE = re.compile(r"\s*\|?[\s:|-]*-[\s:|-]*$")
_DELIMITERS = ",;\t"
MAX_HEADER = 1000
_HEADING = re.compile(r"(#{1,6})[ \t]+(\S.*)")
_FENCE = re.compile(r"\s*(?:```|~~~)")
MAX_HEADINGS = 200
# A longer rest is not the end of one sentence.
MAX_REST = 400
_FEWEST_WORDS = 5
_ENDING = 60


class Table(NamedTuple):
    start: int
    end: int
    body: int  # where the rows after the column names start
    header: str


class Passage(NamedTuple):
    text: str
    line_start: int
    line_end: int


class Cut(NamedTuple):
    """A sentence that goes on at the top of the next page."""

    ending: str  # the last words of the page, above what is repeated on each page
    rest: str


def _key(line: str) -> str:
    """The line without its numbers: "Page 2 of 9" is the same line on every page."""
    return re.sub(r"[\W\d_]+", "", line).lower()


def cut_sentences(pages: List[str]) -> List[Optional[Cut]]:
    """For each page, the sentence that the end of the page cuts in two."""
    keys = [{_key(line) for line in page.splitlines()} for page in pages]
    count = Counter(key for page in keys for key in page)
    repeated = {key for key, times in count.items() if times >= max(2, 0.5 * len(pages))}
    texts = [
        [line.strip() for line in page.splitlines() if _key(line) and _key(line) not in repeated]
        for page in pages
    ]
    cuts: List[Optional[Cut]] = []
    for lines, following in zip(texts, texts[1:]):
        cuts.append(None)
        if not lines or not following or lines[-1].startswith("|"):
            continue
        line = lines[-1]
        # A small letter goes on with a sentence. Few words are a title or a label.
        if (
            line[-1] in ".!?:;…"
            or len(line.split()) < _FEWEST_WORDS
            or not following[0][0].islower()
        ):
            continue
        rest = ""
        for part in following:
            if part.startswith("|"):
                break
            rest = f"{rest} {part}".strip()
            if end := re.search(r"[.!?](?=\s|$)", rest):
                if end.end() <= MAX_REST:
                    cuts[-1] = Cut(line[-_ENDING:], rest[: end.end()])
                break
            if len(rest) > MAX_REST:
                break
    if pages:
        cuts.append(None)
    return cuts


def _fields(line: str, delimiter: str) -> int:
    row = next(csv.reader([line], delimiter=delimiter), [])
    return sum(bool(cell.strip()) for cell in row)


def _delimited_table(text: str, lines: List[re.Match]) -> Optional[Table]:
    """A page that is a sheet or a CSV file as a whole."""
    if len(lines) < 3:
        return None
    sample = [line[0] for line in lines[:200] if not line[0].startswith("# Sheet: ")]
    for delimiter in _DELIMITERS:
        # A comma in a sentence has a space after it, or is part of "1,250".
        between = re.compile(rf"(?<!\d){delimiter}(?! )|{delimiter}(?! |\d{{3}}\b)")
        cells = [_fields(line, delimiter) if between.search(line) else 0 for line in sample]
        if sum(count >= 2 for count in cells) < 0.7 * len(cells):
            continue
        # Titles above the column names fill fewer cells.
        widest = max(cells[:10])
        names = sample[cells.index(widest)]
        head = next(line for line in lines if line[0] == names)
        header = names
        if lines[0][0].startswith("# Sheet: "):
            header = f"{lines[0][0]}\n{names}"
        return Table(0, len(text), head.end(), header)
    return None


def _tables(text: str) -> List[Table]:
    lines = list(_LINE.finditer(text))
    whole = _delimited_table(text, lines)
    if whole:
        return [whole]
    tables, index = [], 0
    while index < len(lines):
        first = index
        while (
            index < len(lines)
            and lines[index][0].lstrip().startswith("|")
            and (index == first or lines[index].start() == lines[index - 1].end() + 1)
        ):
            index += 1
        if index - first >= 3:
            head = lines[first + 1] if _RULE.match(lines[first + 1][0]) else lines[first]
            header = text[lines[first].start() : head.end()]
            tables.append(Table(lines[first].start(), lines[index - 1].end(), head.end(), header))
        index = max(index, first + 1)
    return tables


def _headings(text: str) -> List[Tuple[int, List[str]]]:
    """Where each section starts, and its headings from the outermost to its own."""
    found, path, code = [], [], False
    for line in _LINE.finditer(text):
        if _FENCE.match(line[0]):
            code = not code
        heading = None if code else _HEADING.match(line[0])
        if heading is None or line[0].startswith("# Sheet: "):
            continue
        level = len(heading[1])
        path = [part for part in path if part[0] < level]
        path.append((level, heading[2].rstrip("# \t")))
        found.append((line.start(), [title for _, title in path]))
    return found


def _pieces(text: str, start: int, end: int, limit: int) -> Iterator[Tuple[int, int]]:
    """Cut a long stretch between lines, else between words."""
    while end - start > limit:
        cut = text.rfind("\n", start + limit // 2, start + limit)
        if cut < 0:
            cut = max(text.rfind(mark, start + limit // 2, start + limit) for mark in " \t")
        cut = cut + 1 if cut >= 0 else start + limit
        yield start, cut
        start = cut
    if start < end:
        yield start, end


def _units(text: str, tables: List[Table], size: int, part: int) -> Iterator[Tuple[int, int]]:
    """Sentences and table rows, as positions in the text."""

    def prose(start: int, end: int) -> Iterator[Tuple[int, int]]:
        for gap in _SENTENCE_END.finditer(text, start, end):
            yield from sentence(start, gap.start())
            start = gap.end()
        yield from sentence(start, end)

    def sentence(start: int, end: int) -> Iterator[Tuple[int, int]]:
        # Small parts let the next passage repeat the end of this one.
        yield from _pieces(text, start, end, part if end - start > size else size)

    position = 0
    for table in tables:
        yield from prose(position, table.start)
        for row in _LINE.finditer(text, table.start, table.end):
            yield from _pieces(text, row.start(), row.end(), size)
        position = table.end
    yield from prose(position, len(text))


def split_page(text: str, size: int, overlap: int) -> List[Passage]:
    """Passages of about *size* characters; each repeats up to *overlap* of the last."""
    tables = _tables(text)
    units = [
        unit for unit in _units(text, tables, size, max(overlap, 20)) if text[slice(*unit)].strip()
    ]
    groups: List[List[Tuple[int, int]]] = []
    current: List[Tuple[int, int]] = []
    for unit in units:
        if current and unit[1] - current[0][0] > size:
            groups.append(current)
            kept = len(current)
            while kept > 1 and current[-1][1] - current[kept - 1][0] <= overlap:
                kept -= 1
            current = current[kept:]
            while current and unit[1] - current[0][0] > size:
                current = current[1:]
        current = [*current, unit]
    if current:
        groups.append(current)

    breaks = [match.start() for match in re.finditer("\n", text)]
    starts = [table.body for table in tables]
    headings = _headings(text)
    sections = [position for position, _ in headings]
    passages = []
    for group in groups:
        start, end = group[0][0], group[-1][1]
        body = text[start:end]
        start += len(body) - len(body.lstrip())
        body = body.strip()
        index = bisect_right(starts, start) - 1
        if index >= 0 and start < tables[index].end and len(tables[index].header) <= MAX_HEADER:
            body = f"{tables[index].header}\n{body}"
        index = bisect_right(sections, start) - 1
        if index >= 0:
            position, titles = headings[index]
            # A passage that starts with its own heading only lacks those above it.
            path = " > ".join(titles[:-1] if position == start else titles)
            if path and len(path) <= MAX_HEADINGS:
                body = f"[{path}]\n{body}"
        first = bisect_left(breaks, start) + 1
        passages.append(Passage(body, first, first + text.count("\n", start, end)))
    return passages

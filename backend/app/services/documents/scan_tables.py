"""Keep the rows of a scanned table together.

Text recognition often reads a table column by column: all names, then all
prices. Nobody can tell afterwards which price belongs to which name.
"""

import re
from statistics import median
from typing import Dict, List, NamedTuple, Optional, Tuple

_NUMBER = re.compile(
    r"[^\W\d_]{0,3}[\s.€$£%<>≤≥~±+-]*\d[\d\s.,:/%€$£<>+-]*(?:[^\W\d_]{1,8}\.?[\d\s/%]*){0,2}$"
)
_PAGE = re.compile(r"[^\W\d_]{2}.*\s(\d{1,4})$")
_NUMBERED = re.compile(r"(?:\d\W*\s)?\d{1,3}\s?[.)]\s")
_ARABIC = re.compile(r"[\u0600-\u06ff]")
_STROKES = "|_—–-=~+<>[]{}().,:;'`\"\\/ "
_LONGEST_CELL = 60
_FEWEST_ROWS = 3


class Line(NamedTuple):
    text: str
    left: int
    top: int
    width: int
    height: int
    # How much it goes down on its way to the right; None when it is too short to tell.
    slope: Optional[float] = 0.0
    confidence: float = 100.0

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height


def _middles(lines: List[Line]) -> Dict[int, float]:
    """The height of each line on the page, as if the page was not tilted.

    A page of a photographed book is curved: the lines nearby say how much.
    """
    # Short lines are always given as level. When most long ones are too, the page is.
    long = [line for line in lines if line.slope is not None and line.width > 6 * line.height]
    tilted = [line for line in long if line.slope]
    if len(tilted) * 4 > len(long):
        long = tilted
    middles = {}
    for line in lines:
        near = sorted(long, key=lambda other: abs(other.top - line.top))[:9]
        slope = median(other.slope for other in near) if near else 0.0
        middles[id(line)] = line.top + line.height / 2 - slope * (line.left + line.width / 2)
    return middles


def _rows(lines: List[Line], middles: Dict[int, float]) -> List[List[Line]]:
    """Lines at the same height, from the top to the bottom."""
    rows: List[List[Line]] = []
    for line in sorted(lines, key=lambda line: middles[id(line)]):
        row = rows[-1] if rows else []
        if row and all(
            middles[id(line)] - middles[id(other)] < 0.5 * min(line.height, other.height)
            and (line.left >= other.right or line.right <= other.left)
            for other in row
        ):
            row.append(line)
        else:
            rows.append([line])
    return rows


def _clear(rows: List[List[Line]], middles: Dict[int, float]) -> bool:
    """False when a cell could belong to two rows: a wrong pair is worse than none."""
    pairs = [
        (middles[id(below)] - middles[id(above)], above, below)
        for first, second in zip(rows, rows[1:])
        for above in first
        for below in second
    ]

    def same_column(one: Line, other: Line) -> bool:
        return one.left < other.right and other.left < one.right

    steps = [step for step, above, below in pairs if same_column(above, below)]
    if not steps:
        return False
    # The lines of a cell are closer than the rows of the table.
    usual = sorted(steps)[len(steps) // 4]
    return all(step >= 0.6 * usual for step, _, _ in pairs)


def _columns(rows: List[List[Line]]) -> List[Tuple[int, int]]:
    """The stretches of the width that hold text, with free space between them."""
    columns: List[Tuple[int, int]] = []
    for line in sorted((line for row in rows for line in row), key=lambda line: line.left):
        if columns and line.left < columns[-1][1]:
            columns[-1] = (columns[-1][0], max(columns[-1][1], line.right))
        else:
            columns.append((line.left, line.right))
    return columns


def _without_edges(rows: List[List[Line]]) -> List[List[Line]]:
    """Leave out the labels of a drawing beside the table: a nearly empty outer column."""
    while len(columns := _columns(rows)) > 2:
        for left, right in (columns[0], columns[-1]):
            inside = [line for row in rows for line in row if left <= line.left < right]
            if len(inside) < 0.4 * len(rows):
                gone = {id(line) for line in inside}
                rows = [[line for line in row if id(line) not in gone] for row in rows]
                rows = [row for row in rows if row]
                break
        else:
            break
    return rows


def _cells(rows: List[List[Line]], columns: List[Tuple[int, int]]) -> List[List[str]]:
    return [
        [
            " ".join(line.text for line in row if left <= line.left < right)
            for left, right in columns
        ]
        for row in rows
    ]


def _number_column(cells: List[List[str]]) -> Optional[int]:
    """The column that is mostly numbers below its name. Text in columns has none."""
    best = None
    for index in range(len(cells[0])):
        filled = [row[index] for row in cells[1:] if row[index]]
        numbers = sum(bool(_NUMBER.match(cell)) for cell in filled)
        if numbers >= _FEWEST_ROWS - 1 and numbers >= 0.7 * len(filled):
            if best is None or numbers > best[0]:
                best = (numbers, index)
    return best and best[1]


def _join_wrapped(
    rows: List[List[Line]], cells: List[List[str]], number: int, middles: Dict[int, float]
) -> List[List[str]]:
    """Put a cell written on several lines back together."""

    def space(index: int) -> int:
        above = max(line.bottom for line in rows[index - 1])
        return min(line.top for line in rows[index]) - above

    def step(index: int) -> float:
        above, below = (
            median(middles[id(line)] for line in row) for row in rows[index - 1 : index + 1]
        )
        return below - above

    full = [
        index for index in range(1, len(rows)) if cells[index][number] and cells[index - 1][number]
    ]
    between = [space(index) for index in full]
    # Lines as far apart as two rows are two rows: the number of one was not read.
    apart = 0.85 * min(map(step, full)) if full else float("inf")
    height = median(line.height for row in rows for line in row)
    close = 0.5 * median(between) if len(between) > 1 else 0.6 * height
    joined = [list(cells[0])]
    numbered = bool(cells[0][number])
    for index in range(1, len(cells)):
        row = cells[index]
        if (
            space(index) < close
            and step(index) < apart
            and not (numbered and any(_NUMBER.match(cell) for cell in row if cell))
        ):
            joined[-1] = [" ".join(filter(None, pair)) for pair in zip(joined[-1], row)]
            numbered = numbered or bool(row[number])
        else:
            joined.append(list(row))
            numbered = bool(row[number])
    return joined


def _is_contents(cells: List[List[str]]) -> bool:
    """True for numbered titles, each with a page number that only goes up."""
    lines = [" ".join(filter(None, row)) for row in cells]
    pages = [int(found[1]) for line in lines if (found := _PAGE.search(line))]
    numbered = sum(bool(_NUMBERED.match(line)) for line in lines)
    steps = list(zip(pages, pages[1:]))
    return (
        len(pages) >= max(_FEWEST_ROWS, 0.4 * len(lines))
        and numbered >= 0.5 * len(lines)
        and sum(after >= before for before, after in steps) >= 0.8 * len(steps)
    )


def _table(rows: List[List[Line]], middles: Dict[int, float]) -> Optional[str]:
    columns = _columns(rows)
    if len(columns) < 2:
        return None
    cells = _cells(rows, columns)
    if any(len(cell) > _LONGEST_CELL for row in cells for cell in row):
        return None
    number = _number_column(cells)
    if number is None or not any(
        row[i] for row in cells for i in range(len(columns)) if i != number
    ):
        return None
    cells = _join_wrapped(rows, cells, number, middles)
    if len(cells) < _FEWEST_ROWS:
        return None
    if _is_contents(cells):  # search knows these lines, and ranks them lower
        return "\n".join(" ".join(filter(None, row)) for row in cells)
    letters = [char for row in cells for cell in row for char in cell if char.isalpha()]
    if sum(bool(_ARABIC.match(char)) for char in letters) * 2 > len(letters):
        cells = [row[::-1] for row in cells]
    written = ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in cells]
    written.insert(1, "|" + " --- |" * len(columns))
    return "\n".join(written)


def _follows(row: List[Line], line: List[Line]) -> bool:
    """True for the second line of the last row's cell."""
    space = min(part.top for part in line) - max(part.bottom for part in row)
    return space < 0.6 * median(part.height for part in row)


def _runs(rows: List[List[Line]]) -> List[List[List[Line]]]:
    """Neighbouring rows that share free space between columns."""
    runs: List[List[List[Line]]] = []
    current: List[List[Line]] = []
    for row in rows:
        if current:
            height = median(line.height for line in current[-1])
            near = min(line.top for line in row) - max(line.bottom for line in current[-1])
            if near < 3 * height and len(_columns([*current, row])) >= max(
                2, len(_columns(current)) - 1
            ):
                current.append(row)
                continue
            runs.append(current)
        current = [row] if len(row) > 1 else []
    runs.append(current)
    trimmed = []
    for run in runs:
        full = max((index for index, row in enumerate(run) if len(row) > 1), default=-1)
        while len(run) - 1 > full and not _follows(run[full], run[full + 1]):
            run = run[:-1]  # text below the table
        run = run[: full + 2]
        if len(run) >= _FEWEST_ROWS:
            trimmed.append(run)
    return trimmed


def _is_stroke(word: Line, usual: float) -> bool:
    """True for a drawn line of the table that was read as a sign or a few letters."""
    if word.text == "-":
        return False
    letters = word.text.strip(_STROKES)
    return not letters or (
        len(letters) <= 3
        and word.confidence < 70
        and not any(char.isdigit() for char in letters)
        and not 0.7 * usual <= word.height <= 1.4 * usual
    )


def pieces(words: List[Line]) -> List[Line]:
    """Cut a line of words where the space is as wide as between two columns."""
    if not words:
        return []
    height = median(word.height for word in words)
    groups: List[List[Line]] = []
    for word in sorted(words, key=lambda word: word.left):
        if groups and word.left - max(other.right for other in groups[-1]) < 1.2 * height:
            groups[-1].append(word)
        else:
            groups.append([word])
    slope = None
    if len(words) > 3:  # the middle of the slopes between all pairs of words
        slopes = [
            (b.top + b.height / 2 - a.top - a.height / 2) / (b.left - a.left)
            for i, a in enumerate(words)
            for b in words[i + 1 :]
            if abs(b.left - a.left) > 3 * height
        ]
        slope = median(slopes) if slopes else None
    # Arabic is read from the right: keep the order of the words.
    order = {id(word): index for index, word in enumerate(words)}
    cut = []
    for group in sorted(groups, key=lambda group: min(order[id(word)] for word in group)):
        left, right = min(word.left for word in group), max(word.right for word in group)
        # Letters differ in height: the middle word stands for all.
        middle = median(word.top + word.height / 2 for word in group)
        size = max(round(height), 1)
        text = " ".join(word.text for word in sorted(group, key=lambda word: order[id(word)]))
        text = text.strip("|_ ")
        if text.startswith("[") and "]" not in text:
            text = text[1:].lstrip()  # the line beside the cell
        cut.append(Line(text, left, round(middle - size / 2), right - left, size, slope))
    return cut


def arrange_words(lines: List[List[Line]]) -> str:
    """Like `arrange`, for lines given word by word."""
    words = [word for line in lines for word in line]
    usual = median(word.height for word in words) if words else 0
    cut = [
        (index, piece)
        for index, line in enumerate(lines)
        for piece in pieces([word for word in line if not _is_stroke(word, usual)])
    ]
    tables = _tables([piece for _, piece in cut])
    instead = {cut[table.members[0]][0]: table.text for table in tables}
    members = {member for table in tables for member in table.members}
    touched = {cut[member][0] for member in members}
    parts = []
    for index, line in enumerate(lines):
        rest = [word.text for word in line]
        if index in touched:
            # What stands beside the table on the same line.
            rest = [
                piece.text
                for at, (of, piece) in enumerate(cut)
                if of == index and at not in members
            ]
        elif any(line) and all(
            _is_stroke(word, usual) and any(table.holds(word) for table in tables) for word in line
        ):
            continue  # drawn lines of the table
        if index in instead:
            parts.append(instead[index])
        if rest or index not in touched:
            parts.append(" ".join(rest))
    return "\n".join(parts)


def arrange(lines: List[Line]) -> str:
    """The text of a page in the order it was read, with its tables row by row."""
    tables = _tables(lines)
    instead = {table.members[0]: table.text for table in tables}
    members = {member for table in tables for member in table.members}
    parts = []
    for index, line in enumerate(lines):
        if index in instead:
            parts.append(instead[index])
        elif index not in members:
            parts.append(line.text)
    return "\n".join(parts)


class _Table(NamedTuple):
    text: str
    members: List[int]  # the places of its lines, in the order they were read
    left: int
    top: int
    right: int
    bottom: int

    def holds(self, word: Line) -> bool:
        across, down = word.left + word.width / 2, word.top + word.height / 2
        around = 2 * word.height
        return (
            self.left - around <= across <= self.right + around
            and self.top - around <= down <= self.bottom + around
        )


def _tables(lines: List[Line]) -> List[_Table]:
    place = {id(line): index for index, line in enumerate(lines)}
    middles = _middles(lines)
    tables = []
    for found in _runs(_rows(lines, middles)):
        run = _without_edges(found)
        if _clear(run, middles) and (written := _table(run, middles)):
            cells = [line for row in run for line in row]
            tables.append(
                _Table(
                    written,
                    sorted(place[id(line)] for line in cells),
                    min(line.left for line in cells),
                    min(line.top for line in cells),
                    max(line.right for line in cells),
                    max(line.bottom for line in cells),
                )
            )
    return tables

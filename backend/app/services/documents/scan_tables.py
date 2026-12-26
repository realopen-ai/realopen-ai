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
_ARABIC = re.compile(r"[\u0600-\u06ff]")
_LONGEST_CELL = 60
_FEWEST_ROWS = 3


class Line(NamedTuple):
    text: str
    left: int
    top: int
    width: int
    height: int
    slope: float = 0.0  # how much it goes down on its way to the right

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
    long = [line for line in lines if line.width > 6 * line.height]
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


def _join_wrapped(rows: List[List[Line]], cells: List[List[str]], number: int) -> List[List[str]]:
    """Put a cell written on several lines back together."""

    def space(index: int) -> int:
        above = max(line.bottom for line in rows[index - 1])
        return min(line.top for line in rows[index]) - above

    between = [
        space(index)
        for index in range(1, len(rows))
        if cells[index][number] and cells[index - 1][number]
    ]
    height = median(line.height for row in rows for line in row)
    close = 0.5 * median(between) if len(between) > 1 else 0.6 * height
    joined = [list(cells[0])]
    numbered = bool(cells[0][number])
    for index in range(1, len(cells)):
        row = cells[index]
        if space(index) < close and not (
            numbered and any(_NUMBER.match(cell) for cell in row if cell)
        ):
            joined[-1] = [" ".join(filter(None, pair)) for pair in zip(joined[-1], row)]
            numbered = numbered or bool(row[number])
        else:
            joined.append(list(row))
            numbered = bool(row[number])
    return joined


def _table(rows: List[List[Line]]) -> Optional[str]:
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
    cells = _join_wrapped(rows, cells, number)
    if len(cells) < _FEWEST_ROWS:
        return None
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


def arrange(lines: List[Line]) -> str:
    """The text of a page in the order it was read, with its tables row by row."""
    place = {id(line): index for index, line in enumerate(lines)}
    instead, taken = {}, set()
    middles = _middles(lines)
    for found in _runs(_rows(lines, middles)):
        run = _without_edges(found)
        if _clear(run, middles) and (written := _table(run)):
            members = [place[id(line)] for row in run for line in row]
            instead[min(members)] = written
            taken.update(members)
    parts = []
    for index, line in enumerate(lines):
        if index in instead:
            parts.append(instead[index])
        elif index not in taken:
            parts.append(line.text)
    return "\n".join(parts)

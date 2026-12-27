"""The tables of a document as SQL tables, for questions that need every row.

Search gives the chat model a few passages: enough to look up a value, but not
to add up a column. Here each table becomes a table in a small database in
memory, with real numbers and dates, and one reading query can be run on it.
"""

import csv
import io
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

MAX_ROWS = 200_000
MAX_RESULT_ROWS = 100
MAX_SECONDS = 5.0
_MAX_COLUMNS = 200
_MAX_VALUE = 1_000_000

_RULE = re.compile(r"\s*\|?[\s:|-]*-[\s:|-]*$")
_CELL_BORDER = re.compile(r"(?<!\\)\|")
_NUMBER = re.compile(
    r"(?P<before>[^\W\d_]{1,4}\.?|[$€£¥])?\s*(?P<sign>[-−+])?\s*(?P<before2>[$€£¥])?\s*"
    r"(?P<digits>\d+(?:[.,'’\s]\d+)*)\s*(?P<after>%|[$€£¥]|[^\W\d_]{1,4}\.?)?"
)
_TOTAL = re.compile(
    r"(?:grand |sub ?|sous[- ]?)?(?:totals?|totaux|total g[eé]n[eé]ral|sum|somme)\b(?!\s*\w+\s+\w)"
    r"|(?:ال)?مجموع|الإجمالي|اجمالي",
    re.IGNORECASE,
)
_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]00:00(?::00)?)?")
_DATE = re.compile(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4})")
_NOTHING = {"", "-", "–", "—", "n/a", "na", "nan", "none", "null", "/"}
_RESERVED = set(
    "all and as asc between by case check column create cross current default delete desc "
    "distinct drop else end escape except exists filter for foreign from full group having if in "
    "index inner insert intersect into is join key left like limit natural not null of offset on "
    "or order outer over partition primary references right row rows select set table then time "
    "to union unique update using values view when where window with".split()
)


@dataclass
class Column:
    name: str  # as written in a query
    label: str  # as written in the document
    kind: str  # "text", "number" or "date"
    unit: str = ""


@dataclass
class DataTable:
    name: str
    title: str
    pages: Tuple[int, int]
    columns: List[Column]
    rows: List[list]
    notes: List[str] = field(default_factory=list)
    file: str = ""


@dataclass
class _Raw:
    title: str
    first: int
    last: int
    header: List[str]
    rows: List[List[str]]


def fold(text: str) -> str:
    """Without accents and capitals: "Café" and "cafe" are the same."""
    parts = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in parts if not unicodedata.combining(char))


# ── Finding the tables ───────────────────────────────────────────────


def _has_digit(cell: str) -> bool:
    return any(char.isdigit() for char in cell)


def _sheet_tables(title: str, page: int, rows: List[List[str]]) -> List[_Raw]:
    """The tables of a sheet or a CSV file. Empty rows can stand between two of them."""
    blocks: List[List[List[str]]] = [[]]
    for row in rows:
        if any(cell.strip() for cell in row):
            blocks[-1].append([cell.strip() for cell in row])
        elif blocks[-1]:
            blocks.append([])
    found: List[_Raw] = []
    for block in blocks:
        filled = [sum(map(bool, row)) for row in block]
        if not block:
            continue
        # Titles above the column names fill fewer cells.
        widest = max(filled[:10])
        head = filled.index(widest)
        names = block[head]
        named = widest > 1 and not any(
            cell.startswith("=") or _number(cell, False) for cell in names if cell
        )
        if found and not (named and len(block) > head + 1):
            found[-1].rows += block  # an empty row inside a table
        elif widest > 1 and len(block) > head + 1:
            above = " ".join(cell for row in block[:head] for cell in row if cell)
            header = names if named else [""] * len(names)
            body = block[head + 1 :] if named else block[head:]
            found.append(_Raw(above[:80] or title, page, page, header, body))
    return found


def _delimited(text: str) -> Optional[List[List[str]]]:
    """The rows of a page that is a CSV file as a whole."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    for delimiter in ";\t,|":
        widths = Counter(len(row) for row in csv.reader(lines[:200], delimiter=delimiter))
        width, times = widths.most_common(1)[0]
        if width > 1 and times >= 0.8 * sum(widths.values()):
            return list(csv.reader(io.StringIO(text), delimiter=delimiter))
    return None


def _markdown_tables(page: int, text: str) -> List[_Raw]:
    found, lines, index = [], text.splitlines(), 0
    title = ""
    while index < len(lines):
        first = index
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            index += 1
        if index - first >= 3 and _RULE.fullmatch(lines[first + 1]):
            cells = [
                [
                    cell.strip().replace("\\|", "|")
                    for cell in _CELL_BORDER.split(line.strip().removeprefix("|"))
                ]
                for line in lines[first:index]
            ]
            cells = [row[:-1] if row and not row[-1] else row for row in cells]
            found.append(_Raw(title, page, page, cells[0], cells[2:]))
        elif index == first:
            if line := lines[index].strip():
                title = line.lstrip("# ")[:80]
            index += 1
    return found


def _raw_tables(pages: Iterable[Tuple[int, str]], filename: str) -> List[_Raw]:
    found: List[_Raw] = []
    stem, _, extension = filename.rpartition(".")
    for number, text in pages:
        if text.startswith("# Sheet: "):
            first, _, rest = text.partition("\n")
            lines = [line for line in rest.split("\n") if not line.startswith("[Comment on ")]
            rows = list(csv.reader(io.StringIO("\n".join(lines))))
            found += _sheet_tables(first.removeprefix("# Sheet: "), number, rows)
            continue
        if extension.lower() in ("csv", "tsv") and (rows := _delimited(text)):
            found += _sheet_tables(stem, number, rows)
            continue
        for table in _markdown_tables(number, text):
            before = found[-1] if found else None
            # The column names of a long table are repeated on each page.
            if before and table.header == before.header and table.first == before.last + 1:
                before.rows += table.rows
                before.last = table.last
            else:
                found.append(table)
    return found


# ── Numbers and dates ────────────────────────────────────────────────


_CURRENCIES = set(
    "EUR USD GBP CHF CAD AUD NZD JPY CNY INR MAD DH DHS TND DZD EGP AED SAR QAR KWD BHD OMR JOD "
    "LBP LYD MRU TRY RUB PLN CZK HUF RON SEK NOK DKK ISK BRL R$ MXN ARS CLP COP PEN ZAR NGN KES "
    "GHS XOF XAF KRW SGD HKD TWD THB IDR MYR RM PHP VND PKR BDT LKR ILS UAH US$ CA$ AU$ FR RS "
    "د.م د.إ ر.س".split()
)


def _number(cell: str, comma_decimal: bool) -> Optional[Tuple[float, str]]:
    """The value and the unit of a cell such as "1 250,50 €", or None."""
    text = cell.strip()
    negative = text.startswith("(") and text.endswith(")")
    match = _NUMBER.fullmatch(text[1:-1].strip() if negative else text)
    if not match:
        return None
    digits = re.sub(r"[\s'’]", "", match["digits"])
    decimal, group = (",", ".") if comma_decimal else (".", ",")
    whole, *parts = digits.replace(group, "").split(decimal)
    if len(parts) > 1:  # "1.250.000" groups by the other mark
        whole, parts = "".join([whole, *parts]), []
    units = [match[name] for name in ("before", "before2", "after") if match[name]]
    if len(units) > 1:
        return None
    # "Room 12", "Week 3" and "A1" are names. Only a currency is written before its number.
    before = match["before"] or match["before2"] or ""
    if before[:1].isalpha() and before.rstrip(".").upper() not in _CURRENCIES:
        return None
    value = float(".".join([whole, *parts]))
    if negative or match["sign"] in ("-", "−"):
        value = -value
    return value, units[0].rstrip(".") if units else ""


def _comma_decimal(cells: List[str]) -> bool:
    """Whether this column writes "2,50" for two and a half."""
    for cell in cells:
        if "," in cell and "." in cell:
            return cell.rfind(",") > cell.rfind(".")
    # "1,250" can be both: a comma groups when three digits always follow it.
    after = [part for cell in cells for part in re.findall(r",(\d+)", cell)]
    if after:
        return any(len(part) != 3 for part in after) or any(
            re.match(r"\D*0,\d", cell) for cell in cells
        )
    # "1.250.000" and no commas: the dot groups.
    return any(re.search(r"\d\.\d{3}\.\d{3}", cell) for cell in cells)


def _as_numbers(cells: List[str]) -> Optional[Tuple[List[Optional[float]], List[str]]]:
    filled = [cell for cell in cells if cell.lower() not in _NOTHING]
    # "007" is a code, and so is a long row of digits such as a phone number.
    if not filled or any(re.match(r"0\d", cell) or re.search(r"\d{16}", cell) for cell in filled):
        return None
    comma = _comma_decimal(filled)
    parsed = [None if cell.lower() in _NOTHING else _number(cell, comma) for cell in cells]
    known = [value for value in parsed if value]
    if len(known) < 0.8 * len(filled):
        return None
    # "A1", "B2" are names: letters before the digits that differ from row to row.
    if len({unit for _, unit in known}) > max(4, 0.2 * len(known)):
        return None
    return (
        [value[0] if value else None for value in parsed],
        [value[1] if value else "" for value in parsed],
    )


def _as_dates(cells: List[str]) -> Optional[Tuple[List[Optional[str]], bool]]:
    """ISO dates, and whether the day and the month could be the other way round."""
    filled = [cell for cell in cells if cell.lower() not in _NOTHING]
    split = []
    for cell in filled:
        if iso := _ISO_DATE.fullmatch(cell):
            split.append((int(iso[1]), int(iso[2]), int(iso[3]), False))
        elif other := _DATE.fullmatch(cell):
            split.append((int(other[4]), int(other[3]), int(other[1]), True))
    if not filled or len(split) < 0.8 * len(filled):
        return None
    written = [(month, day) for _, month, day, turned in split if turned]
    american = any(month > 12 for month, _ in written)
    unclear = bool(written) and not american and all(day <= 12 for _, day in written)
    dates: List[Optional[str]] = []
    for cell in cells:
        iso, other = _ISO_DATE.fullmatch(cell), _DATE.fullmatch(cell)
        try:
            if iso:
                dates.append(date(int(iso[1]), int(iso[2]), int(iso[3])).isoformat())
            elif other:
                day, month = int(other[1]), int(other[3])
                if american:
                    day, month = month, day
                dates.append(date(int(other[4]), month, day).isoformat())
            else:
                dates.append(None)
        except ValueError:
            dates.append(None)
    return dates, unclear


# ── From cells to a table ────────────────────────────────────────────


def _identifier(label: str, fallback: str, taken: set) -> str:
    name = re.sub(r"\W+", "_", fold(label)).strip("_")[:40] or fallback
    if name[0].isdigit():
        name = f"c_{name}"
    if name in _RESERVED:
        name = f"{name}_"
    unique, number = name, 2
    while unique in taken:
        unique, number = f"{name}_{number}", number + 1
    taken.add(unique)
    return unique


def _some(values: List[str]) -> str:
    distinct = list(dict.fromkeys(values))
    return ", ".join(f'"{value[:30]}"' for value in distinct[:3]) + (
        ", …" if len(distinct) > 3 else ""
    )


def _table(raw: _Raw, name: str) -> Optional[DataTable]:
    width = min(max(map(len, [raw.header, *raw.rows])), _MAX_COLUMNS)
    rows = [(row + [""] * width)[:width] for row in raw.rows if any(row)]
    rows = [row for row in rows if row != (raw.header + [""] * width)[:width]]
    notes = []
    # "Notes: …" below the rows of a table is not one of them.
    while width > 2 and len(rows) > 1 and rows[-1][0] and not any(rows[-1][1:]):
        if len(rows[-1][0]) < 20:
            break
        notes.append(f'Below the table: "{rows.pop()[0][:150]}"')
    # Adding up a column must not count its total again.
    totals = [row for row in rows if _TOTAL.match(next(cell for cell in row if cell))]
    if totals and len(totals) < len(rows):
        rows = [row for row in rows if row not in totals]
        shown = "; ".join(" | ".join(filter(None, row)) for row in totals[:3])
        notes.append(f"{len(totals)} total row(s) of the document left out: {shown[:200]}")
    if not rows:
        return None
    columns: List[Column] = []
    values: List[list] = []
    taken: set = set()
    for index in range(width):
        label = raw.header[index] if index < len(raw.header) else ""
        cells = [row[index] for row in rows]
        if not label and not any(cells):
            continue
        column = Column(_identifier(label, f"column_{index + 1}", taken), label, "text")
        columns.append(column)
        written: list = [cell or None for cell in cells]
        if dates := _as_dates(cells):
            column.kind, (written, unclear) = "date", dates
            if unclear:
                notes.append(f"{column.name}: dates were read as day/month/year")
        elif numbers := _as_numbers(cells):
            column.kind, (written, units) = "number", numbers
            kinds = {unit for unit, value in zip(units, written) if value is not None}
            if len(kinds) == 1:
                column.unit = kinds.pop()
            else:  # euros and dollars must not be added up
                extra = Column(_identifier(f"{column.name}_unit", "unit", taken), "", "text")
                notes.append(f"{column.name} has several units: see {extra.name}")
        values.append(written)
        if column.kind == "number" and not column.unit and len(kinds) > 1:
            columns.append(extra)
            values.append([unit or None for unit in units])
        lost = [
            cell
            for cell, value in zip(cells, written)
            if value is None and cell.lower() not in _NOTHING
        ]
        if lost:
            notes.append(
                f"{column.name}: {len(lost)} value(s) could not be read as a {column.kind} "
                f"and count as empty: {_some(lost)}"
            )
    if len(columns) < 2:
        return None
    return DataTable(
        name, raw.title, (raw.first, raw.last), columns, [list(row) for row in zip(*values)], notes
    )


def tables_in(pages: Iterable[Tuple[int, str]], filename: str) -> List[DataTable]:
    """The tables of a document, given the number and the text of its pages."""
    tables, count = [], 0
    for raw in _raw_tables(pages, filename):
        table = _table(raw, f"t{len(tables) + 1}")
        if table is None:
            continue
        table.file = filename
        count += len(table.rows)
        if count > MAX_ROWS:
            raise ValueError(f"The tables hold more than {MAX_ROWS:,} rows.")
        tables.append(table)
    return tables


# ── Asking them ──────────────────────────────────────────────────────


@dataclass
class Answer:
    columns: List[str]
    rows: List[tuple]
    more: bool  # there are more rows than given
    tables: List[str] = field(default_factory=list)  # that the query read


_ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


def _like(pattern: Optional[str], value: Optional[object]) -> Optional[bool]:
    """LIKE that finds "Café" for "cafe" in every language."""
    if pattern is None or value is None:
        return None
    parts = re.split(r"([%_])", fold(str(pattern)))
    found = "".join({"%": ".*", "_": "."}.get(part, re.escape(part)) for part in parts)
    return re.fullmatch(found, fold(str(value)), re.DOTALL) is not None


def _compare(one: str, other: str) -> int:
    one, other = fold(one), fold(other)
    return (one > other) - (one < other)


def _open(tables: List[DataTable]) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.create_collation("folded", _compare)
    connection.create_function("like", 2, _like, deterministic=True)
    kinds = {"text": "TEXT COLLATE folded", "number": "REAL", "date": "TEXT"}
    for table in tables:
        columns = ", ".join(f'"{column.name}" {kinds[column.kind]}' for column in table.columns)
        connection.execute(f'CREATE TABLE "{table.name}" ({columns})')
        marks = ", ".join("?" * len(table.columns))
        connection.executemany(f'INSERT INTO "{table.name}" VALUES ({marks})', table.rows)
    names = {table.name for table in tables}
    for name, table in _other_names(tables).items():
        if name.casefold() not in names:
            connection.execute(f'CREATE VIEW "{name}" AS SELECT * FROM "{table.name}"')
            names.add(name.casefold())
    connection.commit()
    return connection


def _other_names(tables: List[DataTable]) -> Dict[str, DataTable]:
    """The titles of the tables and the file name, which a query often uses instead of "t1"."""
    found: Dict[str, List[DataTable]] = {}
    for table in tables:
        stem = table.file.rsplit(".", 1)[0]
        labels = [label for label in (table.title, stem, table.file) if label]
        names = {label.replace('"', "") for label in labels}
        for name in names | {_identifier(label, "table", set()) for label in labels}:
            if name and len(name) <= 60 and not name.casefold().startswith("sqlite_"):
                found.setdefault(name, []).append(table)
    return {name: same[0] for name, same in found.items() if len(same) == 1}


def bare(name: str) -> str:
    """A column name without what a query often changes: spaces, marks and the Arabic article."""
    return re.sub(r"^ال(?=\w{2})", "", re.sub(r"[\W_]+", " ", fold(name)).strip())


def _with_known_names(sql: str, tables: List[DataTable]) -> str:
    """Column names in quotes as the document writes them → the names in the tables.

    Arabic names are also found without quotes: models drop or add their article.
    """
    known: Dict[str, set] = {}
    for table in tables:
        for column in table.columns:
            for name in (column.label, column.name):
                known.setdefault(bare(name), set()).add(column.name)

    def replace(match: re.Match) -> str:
        if match[0].startswith("'"):
            return match[0]  # a text, not a name
        names = known.get(bare(match[0]), set())
        return f'"{next(iter(names))}"' if len(names) == 1 else match[0]

    return re.sub(
        r"""'(?:[^']|'')*'|"[^"]*"|`[^`]*`|\[[^\]]*\]|[\u0621-\u064a][\w\u064b-\u0652]*""",
        replace,
        sql,
    )


def query(tables: List[DataTable], sql: str) -> Answer:
    """Run one reading query. Raises ValueError with a reason the model can act on."""
    connection = _open(tables)
    read = set()

    def allow(action, name, *_):
        if action == sqlite3.SQLITE_READ:
            read.add(name)
        return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY

    try:
        # Otherwise a wrong column name in quotes is taken for a text, and its sum is 0.
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE)
        connection.set_authorizer(allow)
        end = time.monotonic() + MAX_SECONDS
        connection.set_progress_handler(lambda: time.monotonic() > end, 10_000)
        try:
            cursor = connection.execute(_with_known_names(sql.strip().rstrip(";"), tables))
            rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        except (sqlite3.Error, sqlite3.Warning, OverflowError) as error:
            reason = str(error)
            if "not authorized" in reason or "prohibited" in reason:
                reason = "only SELECT queries on the tables of the document are possible"
            elif "interrupted" in reason:
                reason = f"the query took longer than {MAX_SECONDS:.0f} seconds"
            raise ValueError(reason) from error
        if cursor.description is None:
            raise ValueError("only SELECT queries on the tables of the document are possible")
        names = [column[0] for column in cursor.description]
        return Answer(
            names,
            rows[:MAX_RESULT_ROWS],
            len(rows) > MAX_RESULT_ROWS,
            [table.name for table in tables if table.name in read],
        )
    finally:
        connection.close()

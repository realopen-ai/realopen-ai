"""Hold a workbook to the values that were read out of the documents one by one.

The field extraction leaves empty what a document does not state, and says in which
currency an amount is. A small model that writes the workbook afterwards fills such a
cell with another date of the document, and drops the currency.
"""

import re
from collections import Counter
from typing import Any, List, NamedTuple, Optional

from openpyxl.utils.cell import coordinate_to_tuple

from app.services.artifacts.excel_columns import CURRENCY_RE, amount_value
from app.services.artifacts.excel_dates import readings, stated_days
from app.services.documents.data_tables import fold
from app.services.documents.fields import EMPTY_CELLS


_RATE_RE = re.compile(r"exchange rate|conversion rate|taux de (?:change|conversion)|سعر الصرف")


class _Table(NamedTuple):
    names: List[str]
    rows: List[List[str]]


def _key(value: Any) -> str:
    """The same value in another way of writing."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"[\W_]+", "", fold(str(value))) if value is not None else ""


def _tables(text: str) -> List[_Table]:
    """The tables of the field extraction in the results of the tools."""
    tables = []
    for part in text.split(EMPTY_CELLS)[:-1]:
        lines = part.rstrip().split("\n")
        start = len(lines)
        while start and lines[start - 1].startswith("|"):
            start -= 1
        cells = [
            [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]] for line in lines[start:]
        ]
        if len(cells) > 2 and all(len(row) == len(cells[0]) for row in cells):
            tables.append(_Table(cells[0], cells[2:]))
    return tables


def _matched(rows: List[List[Any]], table: _Table) -> List[Optional[List[str]]]:
    """The one document that each row of the workbook is about."""
    keys = [{_key(cell) for cell in row} - {""} for row in rows]
    seen = Counter(key for row in keys for key in row)
    stated = Counter(key for row in table.rows for key in {_key(cell) for cell in row})
    matched = []
    for row in keys:
        named = [source for source in table.rows if _key(source[0]) in row]
        # Else its number: not a date or total that another row or document has too.
        found = named or [
            source
            for source in table.rows
            if any(
                len(key) > 2 and key in row and stated[key] == seen[key] == 1
                for key in map(_key, source)
            )
        ]
        matched.append(found[0] if len(found) == 1 else None)
    return matched


def _words(name: Any) -> set:
    return set(re.findall(r"\w+", fold(str(name))))


def _columns(headers: List[Any], pairs: List[tuple], names: List[str]) -> dict:
    """Which column of the workbook holds which extracted field → {field: column}."""
    columns: dict = {}
    keys = [_key(header) for header in headers]
    for field, name in enumerate(names):
        if keys.count(_key(name)) == 1:
            columns[field] = keys.index(_key(name))
    for field, name in enumerate(names):
        free = [at for at in range(len(headers)) if at not in columns.values()]
        if field in columns or not free:
            continue
        # In another language or in other words: the column with the same values.
        same = {
            at: sum(_same(row[at], source[field]) for row, source in pairs if at < len(row))
            for at in free
        }
        best = max(same, key=same.get)
        if same[best] and list(same.values()).count(same[best]) == 1:
            columns[field] = best
            continue
        words = _words(name)
        close = [
            at for at in free if (own := _words(headers[at])) and (own <= words or words <= own)
        ]
        if len(close) == 1:
            columns[field] = close[0]
    return columns


def _number(cell: Any) -> Optional[float]:
    if isinstance(cell, bool) or not isinstance(cell, (int, float, str)):
        return None
    if isinstance(cell, (int, float)):
        return float(cell)
    # "GBP 258.60" and "258.60 GBP"
    bare = re.sub(
        rf"^{CURRENCY_RE.pattern}\s*|\s*{CURRENCY_RE.pattern}$", "", cell.strip(), flags=re.I
    )
    return amount_value(bare)


def _same(cell: Any, value: str) -> bool:
    if cell in (None, "") or not value:
        return False
    # "6 May 2025" is "6 mai 2025".
    if readings(cell) & readings(value):
        return True
    number = _number(value)
    return _key(cell) == _key(value) or (number is not None and _number(cell) == number)


def keep_extracted(spec: dict, sources: str) -> List[str]:
    """Correct the rows of a workbook in place → the values that were taken out."""
    tables = _tables(sources)
    stated = _key(sources) if tables else ""
    days = stated_days(sources) if tables else set()
    removed: List[str] = []
    for sheet in (spec.get("sheets") or []) if tables else []:
        for made in sheet.get("tables") or []:
            headers = made.get("headers") or []
            rows = [row for row in made.get("rows") or [] if isinstance(row, list)]
            # The last extraction counts: the model may have asked again.
            for table in reversed(tables):
                pairs = [(row, found) for row, found in zip(rows, _matched(rows, table)) if found]
                if not pairs:
                    continue
                filled = False
                for field, at in _columns(headers, pairs, table.names).items():
                    if field == 0:
                        continue
                    for row, source in pairs:
                        value, cell = source[field], row[at] if at < len(row) else None
                        if not value:
                            # A date that the model works out itself stands nowhere.
                            if re.search(r"\d", str(cell or "")) and (
                                _key(cell) in stated or readings(cell) & days
                            ):
                                removed.append(f"{headers[at]} of {source[0]}")
                                row[at] = None
                        elif cell in (None, ""):
                            row.extend([None] * (at + 1 - len(row)))
                            row[at] = value
                            filled = True
                        elif _same(cell, value) and (
                            CURRENCY_RE.search(value)
                            # "[F-0098]" for F-0098
                            or (str(cell).startswith("[") and not value.startswith("["))
                        ):
                            row[at] = value
                if filled:
                    # Written about the values that were missing.
                    sheet.pop("notes", None)
                break
    return removed


def drop_invented_rates(spec: dict, sources: str) -> bool:
    """Take out the tables of exchange rates that a model adds to the extracted values.

    *sources* holds the request too, which can give a rate.
    """
    if not _tables(sources):
        return False
    stated = {float(number.replace(",", ".")) for number in re.findall(r"\d+(?:[.,]\d+)?", sources)}
    dropped = False
    for sheet in spec.get("sheets") or []:
        made = sheet.get("tables") or []
        kept = [table for table in made if not _has_other_rate(table, stated)]
        if kept and len(kept) < len(made):
            sheet["tables"] = kept
            dropped = True
            gone = [table for table in made if table not in kept]
            formulas = sheet.get("formulas")
            if isinstance(formulas, dict):
                sheet["formulas"] = {
                    cell: formula
                    for cell, formula in formulas.items()
                    if not any(_is_under(cell, table) for table in gone)
                }
            elif isinstance(formulas, list):
                sheet["formulas"] = [
                    entry
                    for entry in formulas
                    if not any(_is_under(_cell(entry), table) for table in gone)
                ]
    return dropped


def _cell(entry: Any) -> Any:
    if isinstance(entry, dict):
        return entry.get("cell")
    return entry[0] if isinstance(entry, list) and entry else None


def _is_under(cell: Any, table: dict) -> bool:
    """Whether a cell is in or below a table."""
    try:
        first, column = coordinate_to_tuple(str(table.get("start_cell") or "A1"))
        row, at = coordinate_to_tuple(str(cell))
    except ValueError:
        return False
    return row >= first and column <= at < column + len(table.get("headers") or [])


def _has_other_rate(table: dict, stated: set) -> bool:
    for at, header in enumerate(table.get("headers") or []):
        if not _RATE_RE.search(fold(str(header))):
            continue
        for row in table.get("rows") or []:
            cell = row[at] if isinstance(row, list) and at < len(row) else None
            number = _number(cell)
            if number is not None and number not in stated | {1.0}:
                return True
    return False


def read_together(evidence: Any) -> bool:
    """Whether values of several documents were read, which one invoice cannot show."""
    texts = (str(item.get("text", "")) for item in evidence or [])
    return any(len(table.rows) > 1 for text in texts for table in _tables(text))


def missing_documents(spec: dict, sources: str) -> List[str]:
    """The documents of the last extraction that no row of the workbook is about."""
    tables = _tables(sources)
    if not tables:
        return []
    found = [
        source
        for sheet in spec.get("sheets") or []
        for made in sheet.get("tables") or []
        for source in _matched(
            [row for row in made.get("rows") or [] if isinstance(row, list)], tables[-1]
        )
    ]
    # A document without any value has nothing to show.
    return [row[0] for row in tables[-1].rows if row not in found and any(row[1:])]

"""Hold a workbook to the values that were read out of the documents one by one.

The field extraction leaves empty what a document does not state, and says in which
currency an amount is. A small model that writes the workbook afterwards fills such a
cell with another date of the document, and drops the currency.
"""

import re
from typing import Any, List, NamedTuple, Optional

from app.services.artifacts.excel_columns import CURRENCY_RE, amount_value
from app.services.documents.data_tables import fold
from app.services.documents.fields import EMPTY_CELLS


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


def _same_row(row: List[Any], table: _Table) -> Optional[List[str]]:
    """The one document that a row of the workbook is about."""
    keys = {_key(cell) for cell in row} - {""}
    found = []
    for candidate in table.rows:
        others = {_key(cell) for other in table.rows if other is not candidate for cell in other}
        # Its file name or number, not a date or total that another one has too.
        if any(len(key) > 2 and key in keys and key not in others for key in map(_key, candidate)):
            found.append(candidate)
    return found[0] if len(found) == 1 else None


def _amount(text: str) -> Optional[tuple]:
    """(number, the text with its currency) of an extracted amount."""
    return (amount_value(text), text) if CURRENCY_RE.search(text) else None


def keep_extracted(spec: dict, sources: str) -> List[str]:
    """Correct the rows of a workbook in place → the values that were taken out."""
    tables = _tables(sources)
    if not tables:
        return []
    stated = _key(sources)
    removed = []
    for sheet in spec.get("sheets") or []:
        for made in sheet.get("tables") or []:
            headers = [_key(header) for header in made.get("headers") or []]
            for row in made.get("rows") or []:
                if not isinstance(row, list):
                    continue
                # The last extraction counts: the model may have asked again.
                for table in reversed(tables):
                    source = _same_row(row, table)
                    if source is None:
                        continue
                    for name, value in list(zip(table.names, source))[1:]:
                        at = headers.index(_key(name)) if _key(name) in headers else -1
                        if not 0 <= at < len(row) or row[at] in (None, ""):
                            continue
                        cell = row[at]
                        if not value:
                            # A date that the model works out itself stands nowhere.
                            if re.search(r"\d", str(cell)) and _key(cell) in stated:
                                removed.append(f"{made['headers'][at]} of {source[0]}")
                                row[at] = None
                        elif (amount := _amount(value)) and amount[0] is not None:
                            if isinstance(cell, bool) or not isinstance(cell, (int, float, str)):
                                continue
                            number = amount_value(cell) if isinstance(cell, str) else float(cell)
                            if number == amount[0]:
                                row[at] = amount[1]
                    break
    return removed

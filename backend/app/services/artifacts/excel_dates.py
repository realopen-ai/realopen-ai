"""Find dates that a model changed while copying them out of documents."""

import re
from typing import Any, List

from app.services.patterns.utils import _DIGITS, to_iso_date

_DATE_IN_TEXT_RE = re.compile(
    r"(?<![\d/.-])(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})(?![\d/-])"
    r"|(?<!\d)\d{1,2}(?:er|st|nd|rd|th)?\s+(?:de\s+)?[^\W\d_]{3,}\.?,?\s+\d{4}(?!\d)"
    r"|(?<![^\W\d_])[^\W\d_]{3,}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}(?!\d)",
    re.IGNORECASE,
)
_TWO_WAYS_RE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")


def readings(value: Any) -> set[str]:
    """The days that a date can mean: "03/04/2026" is 3 April or 4 March."""
    if not isinstance(value, str):
        return set()
    text = value.translate(_DIGITS).strip()
    if iso := to_iso_date(text):
        return {iso}
    if match := _TWO_WAYS_RE.fullmatch(text):
        one, two, year = match.groups()
        days = (to_iso_date(f"{year}-{two}-{one}"), to_iso_date(f"{year}-{one}-{two}"))
        return {day for day in days if day}
    return set()


def stated_days(text: str) -> set[str]:
    """Every day that a text names, in any of its ways to write one."""
    found = _DATE_IN_TEXT_RE.finditer(text.translate(_DIGITS))
    return {day for match in found for day in readings(match[0])}


def changed_dates(spec: dict, sources: str) -> List[tuple]:
    """(header, date) of dates that no source states, in columns copied from them.

    A column counts as copied when the sources state at least half of its dates, so
    that a schedule which the model works out itself is left alone.
    """
    stated = stated_days(sources)
    if not stated:
        return []
    changed = []
    for sheet in spec["sheets"]:
        for table in sheet.get("tables") or []:
            rows = [row for row in table["rows"] if isinstance(row, list)]
            for index, header in enumerate(table["headers"]):
                cells = [row[index] for row in rows if index < len(row)]
                dates = [(cell, days) for cell in cells if (days := readings(cell))]
                wrong = [cell for cell, days in dates if not days & stated]
                if wrong and len(wrong) * 2 <= len(dates):
                    changed += [(str(header), cell) for cell in wrong]
    return changed

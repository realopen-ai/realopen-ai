"""Continue the rows of a table downwards, like Excel's fill handle."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any, List, Optional

_MONTHS = [
    "January February March April May June July August September October November December",
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
    "Janvier Février Mars Avril Mai Juin Juillet Août Septembre Octobre Novembre Décembre",
    "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر",
]
_MONTH_LISTS = [names.split() for names in _MONTHS]
_NUMBERED_RE = re.compile(r"^(.*?)(\d{1,9})$", re.DOTALL)


def _add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return day.replace(year=year, month=month + 1, day=min(day.day, last))


def next_label(previous: Any, value: Any, steps: int) -> Optional[Any]:
    """The date, month or numbered label *steps* rows after *value*.

    None when the two last values are not such a series.
    """
    if isinstance(value, date) and isinstance(previous, date) and type(value) is type(previous):
        months = (value.year - previous.year) * 12 + value.month - previous.month
        if months and value.day == previous.day:
            return _add_months(value, months * steps)
        return value + timedelta(days=(value - previous).days * steps)
    if not isinstance(value, str) or not isinstance(previous, str) or value == previous:
        return None
    for names in _MONTH_LISTS:
        lower = [name.lower() for name in names]
        if value.lower() in lower and previous.lower() in lower:
            place = lower.index(value.lower())
            step = (place - lower.index(previous.lower())) % 12
            name = names[(place + step * steps) % 12]
            return name.lower() if value.islower() else name
    a, b = _NUMBERED_RE.match(previous), _NUMBERED_RE.match(value)
    if a and b and a[1] == b[1] and int(b[2]) != int(a[2]):
        number = int(b[2]) + (int(b[2]) - int(a[2])) * steps
        return f"{b[1]}{number}" if number >= 0 else None
    return None


def can_continue(rows: List[List[Any]]) -> bool:
    """Whether the last row can be copied down and still make sense.

    A list of products or invoice lines cannot: copies would be invented data.
    """
    if not rows:
        return False
    last = rows[-1]
    previous = rows[-2] if len(rows) > 1 else [None] * len(last)
    changes = False
    for before, value in zip(previous, last):
        if isinstance(value, str) and value.startswith("="):
            changes = True
        elif isinstance(value, str) and isinstance(before, str) and value != before:
            if next_label(before, value, 1) is None:
                return False
            changes = True
        elif len(rows) > 1 and value != before:
            changes = True
    return changes

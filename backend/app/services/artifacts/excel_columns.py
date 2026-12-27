"""Read the text values of a table column as numbers, without losing data.

Models often write "$1,250", "5.2%" or "1 250,50 €" as text, which Excel leaves
out of its sums. One value can be ambiguous ("1,234"), so a column is read as a
whole, and its unit becomes a number format. Text that is not surely a number
is kept as it is.
"""

from __future__ import annotations

import re
from typing import Any, List, NamedTuple, Optional

_SPACE = "[ \u00a0\u202f]"
_CURRENCY = r"[€$£¥]|USD|EUR|GBP|CHF|CAD|JPY|MAD|DHS?|درهم|دراهم"
CURRENCY_RE = re.compile(rf"(?<![^\W\d_])(?:{_CURRENCY})(?![^\W\d_])", re.IGNORECASE)
_SAME_CURRENCY = {"€": "EUR", "£": "GBP", "DHS": "DH", "درهم": "DH", "دراهم": "DH"}
_UNIT_VALUE_RE = re.compile(
    rf"^(?P<sign>[+-]?)(?P<before>{_CURRENCY})?{_SPACE}?(?P<number>[+-]?[\d.,]*\d(?:{_SPACE}\d{{3}})*"
    rf"(?:[.,]\d+)?){_SPACE}?(?P<after>{_CURRENCY}|%)?$",
    re.IGNORECASE,
)
_ENGLISH_RE = re.compile(r"^[+-]?(?:[1-9]\d{0,2}(?:,\d{3})+|0|[1-9]\d*)?(?:\.\d+)?$")
_EUROPEAN_RE = re.compile(r"^[+-]?(?:[1-9]\d{0,2}(?:\.\d{3})+|0|[1-9]\d*)(?:,\d+)?$")
_THOUSANDS_RE = re.compile(r"^[+-]?[1-9]\d{0,2}(?:,\d{3})+$")

# Columns of labels: "3.10" is a version, not the number 3.1.
_LABEL_HEADER_RE = re.compile(
    r"\b(?:version|sku|codes?|zip|postcode|postal|phone|t[ée]l(?:[ée]phone)?|mobile|"
    r"isbn|iban|serial|ref|r[ée]f(?:[ée]rence)?)\b|الإصدار|إصدار|رمز|هاتف",
    re.IGNORECASE,
)
# Numbers whose sum means nothing.
_NOT_SUMMED_HEADER_RE = re.compile(
    r"\b(?:year|ann[ée]e|founded|launched|released|id|no|n°|rank|rang|rate|taux|"
    r"deadline|(?<!to )dates?|percent(?:age)?|pourcentage|average|avg|moyenne|rating|score|age|âge)\b|"
    r"\b(?:number\b(?!\s+of\b)|num[ée]ro\b)|رقم|تاريخ|échéance|"
    r"\b(?:unit|per)\b.*\b(?:price|cost)\b|\b(?:price|cost)\b.*\bper\b|"
    r"\b(?:prix|co[ûu]t)\b.*\bunitaire\b|[#%]|n°|سنة|السنة|نسبة|متوسط|سعر الوحدة",
    re.IGNORECASE,
)


_CURRENCY_HEADER_RE = re.compile(r"\b(?:currency|devise|monnaie)\b|عملة|العملة", re.IGNORECASE)
_MONEY_HEADER_RE = re.compile(
    r"\b(?:totals?|amounts?|prices?|costs?|paid|due|tax|vat|montants?|prix|co[ûu]ts?|tva|ttc|ht)\b"
    r"|مبلغ|المبلغ|إجمالي|الإجمالي|المجموع|السعر|سعر|الضريبة",
    re.IGNORECASE,
)


class Amount(float):
    """A number in a column with several currencies, with its own format."""

    def __new__(cls, value: float, unit: str = "", number_format: str = "#,##0.00"):
        amount = super().__new__(cls, value)
        amount.unit = unit
        amount.number_format = number_format
        return amount


class Column(NamedTuple):
    values: List[Any]
    number_format: Optional[str]
    # Whether text that still looks like a number must stay text.
    keep_text: bool


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _to_number(text: str, european: bool):
    text = text.replace(".", "").replace(",", ".") if european else text.replace(",", "")
    return float(text) if "." in text else int(text)


def _currency_format(unit: str, before: bool, decimals: bool) -> str:
    digits = "#,##0.00" if decimals else "#,##0"
    if len(unit) > 1:
        unit = unit.upper()
    return f'"{unit}"{digits}' if before and len(unit) == 1 else f'{digits} "{unit}"'


def _read_amount(number: str, unit: str, before: bool) -> Optional[Amount]:
    """An amount that can be read in one way only, or None: "1,234 €" has two."""
    readings = {
        _to_number(number, european)
        for european, pattern in ((False, _ENGLISH_RE), (True, _EUROPEAN_RE))
        if pattern.match(number)
    }
    if len(readings) != 1:
        return None
    style = _currency_format(unit, before, True) if unit else "#,##0.00"
    return Amount(readings.pop(), _SAME_CURRENCY.get(unit, unit), style)


def amount_value(text: str) -> Optional[float]:
    """The number of a text such as "5 220,00 DH", or None when it is not surely one."""
    match = _UNIT_VALUE_RE.match(text.strip())
    if not match or match["after"] == "%":
        return None
    number = match["sign"] + re.sub(_SPACE, "", match["number"])
    amount = _read_amount(number, "", False)
    return None if amount is None else float(amount)


def mixed_currencies(headers: List[Any], rows: List[List[Any]]) -> set:
    """Column indices (0-based) of amounts in several currencies, which have no sum."""
    columns = [[row[i] for row in rows if i < len(row)] for i in range(len(headers))]
    mixed = {
        i
        for i, cells in enumerate(columns)
        if len({cell.unit for cell in cells if isinstance(cell, Amount) and cell.unit}) > 1
    }
    for header, cells in zip(headers, columns):
        names = {str(cell).strip().upper() for cell in cells if cell not in (None, "")}
        if (
            _CURRENCY_HEADER_RE.search(str(header))
            and len({_SAME_CURRENCY.get(name, name) for name in names}) > 1
        ):
            mixed |= {i for i, name in enumerate(headers) if _MONEY_HEADER_RE.search(str(name))}
    return mixed


def read_column(header: Any, values: List[Any]) -> Column:
    """Read one column, given with its header."""
    if _LABEL_HEADER_RE.search(str(header)):
        return Column(list(values), None, True)

    found = {}  # position → (number text, unit, unit comes first)
    for i, value in enumerate(values):
        match = isinstance(value, str) and _UNIT_VALUE_RE.match(value.strip())
        if not match or (match["before"] and match["after"]):
            continue
        number = match["sign"] + re.sub(_SPACE, "", match["number"])
        if not (_ENGLISH_RE.match(number) or _EUROPEAN_RE.match(number)):
            continue
        if len(re.sub(r"\D", "", number)) > 15:
            continue  # Excel would round a card or account number
        unit = (match["before"] or match["after"] or "").upper()
        found[i] = (number, unit, bool(match["before"]))
    if not found:
        return Column(list(values), None, False)

    units = {unit for _number, unit, _before in found.values()} - {""}
    plain = any(not unit for _number, unit, _before in found.values()) or any(
        _is_number(value) for value in values
    )
    if len(units) > 1 and "%" not in units:
        amounts = {i: _read_amount(*parts) for i, parts in found.items()}
        if None not in amounts.values():
            return Column([amounts.get(i, v) for i, v in enumerate(values)], None, False)
    if len(units) > 1 or ("%" in units and plain):
        return Column(list(values), None, True)  # no single format fits
    unit = next(iter(units), "")

    numbers = [number for number, _unit, _before in found.values()]
    english = all(_ENGLISH_RE.match(number) for number in numbers)
    european = all(_EUROPEAN_RE.match(number) for number in numbers)
    grouped = [number for number in numbers if _THOUSANDS_RE.match(number)]
    if not english and not european:
        return Column(list(values), None, True)
    if english and european and any(re.search(r"[.,]", number) for number in numbers):
        # "1,234" or "1.234": thousands, or three decimals?
        if any("." in number for number in numbers) and unit not in ("", "%"):
            return Column(list(values), None, True)
        if grouped and not unit and len(grouped) < 2:
            return Column(list(values), None, True)

    out = list(values)
    decimals = 0
    for i, (number, _unit, _before) in found.items():
        parsed = _to_number(number, european and not english)
        if isinstance(parsed, float):
            decimals = max(decimals, len(re.split(r"[.,]", number)[-1]))
        out[i] = round(parsed / 100, 12) if unit == "%" else parsed

    if unit == "%":
        number_format = "0." + "0" * min(decimals, 4) + "%" if decimals else "0%"
    elif unit:
        before = next(before for _number, u, before in found.values() if u)
        number_format = _currency_format(unit, before, decimals > 0)
    elif grouped:
        number_format = "#,##0.00" if decimals else "#,##0"
    else:
        number_format = None
    return Column(out, number_format, False)


def can_be_summed(header: Any, values: List[Any], first: bool = False) -> bool:
    """Whether adding up the numbers of this column means something."""
    numbers = [value for value in values if _is_number(value)]
    if not numbers or _NOT_SUMMED_HEADER_RE.search(str(header)):
        return False
    numbering = first and len(numbers) > 2 and numbers == list(range(1, len(numbers) + 1))
    return not numbering

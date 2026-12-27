"""
Shared helpers for the deterministic workbook patterns.

Everything a pattern needs from outside its own module lives here:
param coercion (models quote numbers, add %, currency symbols…),
currency number formats, and tiny formatting/lookup utilities.

Pattern modules import from this package:

    from app.services.patterns.utils import to_number, _pick, money

Nothing pattern-specific lives here — keep this module generic so
every pattern (current and future) can rely on it.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ── Shared number formats ──────────────────────────────────────────────

# Plain money (no currency symbol) — the fallback when no currency is
# specified. Display rounding only; patterns NEVER put ROUND() inside
# formulas (rounding in formulas accumulates decimal-level drift,
# e.g. an amortization balance ending at 0.14 instead of 0).
MONEY_FMT = "#,##0.00"
QTY_FMT = "#,##0.##"
MONTH_FMT = "mmm yyyy"
PCT_FMT = "0.00%"

# Currency → Excel number format with the symbol baked in.
CURRENCY_SYMBOLS: Dict[str, str] = {
    "USD": '"$"#,##0.00',
    "EUR": '#,##0.00" €"',
    "GBP": '"£"#,##0.00',
    "JPY": '"¥"#,##0',
    "CHF": '"CHF "#,##0.00',
    "CAD": '"CA$"#,##0.00',
    "AUD": '"A$"#,##0.00',
    "MAD": '#,##0.00" DH"',
    "INR": '"₹"#,##0.00',
    "CNY": '"¥"#,##0.00',
    "BRL": '"R$"#,##0.00',
    "ZAR": '"R"#,##0.00',
}

# Other currencies are written after the amount, with the decimals they use.
_OTHER_CURRENCIES = {
    '#,##0.00" {}"': (
        "AED ARS BDT BGN COP CZK DKK DZD EGP GEL GHS HKD HUF IDR ILS KES LKR MRU MXN MYR NGN NOK "
        "NZD PEN PHP PKR PLN QAR RON RSD RUB SAR SEK SGD THB TRY TWD UAH UYU"
    ),
    '#,##0" {}"': "CLP GNF KRW PYG RWF UGX VND XAF XOF",
    '#,##0.000" {}"': "BHD IQD JOD KWD LYD OMR TND",
}
CURRENCY_SYMBOLS.update(
    {code: fmt.format(code) for fmt, codes in _OTHER_CURRENCIES.items() for code in codes.split()}
)

# "$" and "dollar" are read as US dollars, "dirham" as Moroccan dirhams.
_CURRENCY_NAMES = {
    name: code
    for code, names in {
        "USD": ("$", "us$", "dollar", "dollars", "دولار"),
        "EUR": ("€", "euro", "euros", "يورو", "اورو", "أورو"),
        "GBP": ("£", "pound", "pounds", "livre sterling", "livres sterling"),
        "MAD": ("dh", "dhs", "dirham", "dirhams", "درهم", "دراهم", "درهم مغربي"),
        "JPY": ("yen", "yens"),
        "INR": ("₹", "rupee", "rupees"),
        "BRL": ("r$",),
        "XOF": ("fcfa", "cfa", "f cfa", "franc cfa", "francs cfa"),
        "SAR": ("ريال سعودي", "saudi riyal", "saudi riyals"),
        "AED": ("درهم اماراتي", "درهم إماراتي", "emirati dirham", "emirati dirhams"),
        "TND": ("دينار تونسي", "dinar tunisien", "dinars tunisiens"),
        "DZD": ("دينار جزائري", "dinar algerien", "dinar algérien", "dinars algériens"),
        "EGP": ("جنيه مصري", "egyptian pound", "egyptian pounds"),
    }.items()
    for name in names
}

# Arabic-Indic and Persian digits, with the Arabic decimal and thousands marks.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪", "01234567890123456789.,%")
_NUMBER_RE = re.compile(r"-?\d+(?:[.,'’]\d+|\s\d{3}(?!\d))*|-?[.,]\d+")
_THOUSAND_RE = re.compile(r"\s*k(?![a-z])", re.IGNORECASE)
_MILLION_RE = re.compile(r"\s*(?:M(?![A-Za-z])|(?i:millions?|mn)(?![A-Za-z])|مليون|ملايين)")
_BILLION_RE = re.compile(r"\s*(?:(?i:billions?|bn|milliards?)(?![A-Za-z])|مليار)")
# Euros and dirhams have two decimals, so "1.250 €" is 1250.
_THOUSANDS_DOT_RE = re.compile(r"-?[1-9]\d{0,2}\.\d{3}")
_TWO_DECIMALS_RE = re.compile(
    r"€|(?<![^\W\d_])(?:eur|euros?|dhs?|mad)(?![^\W\d_])|درهم", re.IGNORECASE
)
# Prices of fuel and energy have three decimals: "1.459 €/L".
_THREE_DECIMALS_RE = re.compile(
    r"(?:/|\b(?:per|par|le|the|a)\b)\s*(?:l|lit(?:er|re)|kwh)\b", re.IGNORECASE
)
# "4 x 90", "90€ × 4", "4 @ 90", but not the x of a word.
_TIMES_RE = re.compile(r"(?<![^\W\d_])[x×*@](?![^\W\d_])", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:T[\d:.Z+-]*)?$")
_NUMERIC_DATE_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")
_NAMED_DATE_RE = re.compile(
    r"^(?:(\d{1,2})(?:er|st|nd|rd|th)?\s+(?:de\s+)?([^\W\d_]{3,})\.?|([^\W\d_]{3,})\.?\s+(\d{1,2})(?:st|nd|rd|th)?)"
    r",?\s+(\d{4})$",
    re.IGNORECASE,
)
# English, French (without accents) and Arabic, as used in Morocco and elsewhere.
_MONTH_NAMES = (
    ("january", "janvier", "يناير"),
    ("february", "fevrier", "فبراير"),
    ("march", "mars", "مارس"),
    ("april", "avril", "ابريل"),
    ("may", "mai", "مايو", "ماي"),
    ("june", "juin", "يونيو"),
    ("july", "juillet", "يوليو", "يوليوز"),
    ("august", "aout", "اغسطس", "غشت"),
    ("september", "septembre", "سبتمبر", "شتنبر"),
    ("october", "octobre", "اكتوبر"),
    ("november", "novembre", "نوفمبر", "نونبر"),
    ("december", "decembre", "ديسمبر", "دجنبر"),
)


# ── Param coercion (models quote numbers, add %, currency…) ──────────


def _parse_number(text: str) -> Optional[float]:
    """One number written in the English, French or Arabic way: "1,200.50", "1 200,50"."""
    spaced = bool(re.search(r"\d\s\d", text))
    text = re.sub(r"[\s'’]", "", text)
    if "," in text and "." in text:
        # The last mark is the decimal one.
        thousands = "," if text.rindex(".") > text.rindex(",") else "."
        text = text.replace(thousands, "").replace(",", ".")
    elif text.count(",") == 1:
        whole, decimals = text.split(",")
        # "1,200" is a thousand; "13,49", "0,500" and "1 200,500" have decimals.
        grouped = len(decimals) == 3 and not spaced and whole.lstrip("-") not in ("", "0")
        text = whole + ("" if grouped else ".") + decimals
    elif text.count(".") > 1:
        text = text.replace(".", "")
    text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def to_number(value: Any) -> Optional[float]:
    """Coerce a classifier param to float; None when not numeric.

    Accepts ints/floats, numeric strings, currency strings
    ("$25,000", "25 000 €", "1 200,50 DH"), and keeps percents as their
    face value (caller decides the /100 semantics). A text with several
    numbers ("2 x 45") has no single value: None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.translate(_DIGITS).replace("\u2212", "-").strip()
        found = list(_NUMBER_RE.finditer(text))
        if len(found) != 1:
            return None
        number = _parse_number(found[0][0])
        if number is not None and _THOUSAND_RE.match(text, found[0].end()):
            number *= 1000
        elif number is not None and _MILLION_RE.match(text, found[0].end()):
            number *= 1_000_000
        elif number is not None and _BILLION_RE.match(text, found[0].end()):
            number *= 1_000_000_000
        elif (
            _THOUSANDS_DOT_RE.fullmatch(found[0][0])
            and _TWO_DECIMALS_RE.search(text)
            and not _THREE_DECIMALS_RE.search(text)
        ):
            number *= 1000
        # "-$50": the sign stands before the currency.
        if number and number > 0 and re.match(r"-\s*\D", text):
            number = -number
        return number
    return None


def to_amount(value: Any) -> Optional[float]:
    """A total sum of money, also written as a multiplication: "4 nights x 90 €" is 360.

    For totals only: in a unit price, a count or "3 x 10" repetitions the parts
    mean something else.
    """
    number = to_number(value)
    if number is not None or not isinstance(value, str) or "%" in value.translate(_DIGITS):
        return number
    parts = [to_number(part) for part in _TIMES_RE.split(value)]
    if len(parts) < 2 or None in parts:
        return None
    return round(math.prod(parts), 2)


def to_rate(value: Any) -> Optional[float]:
    """Annual interest rate → decimal fraction (0.065 for 6.5%).

    Strings with "%" are divided by 100. Bare numbers > 1 are treated
    as percent (a rate of 100%+ doesn't occur in practice); ≤ 1 stays
    a decimal fraction.
    """
    had_percent = isinstance(value, str) and "%" in value.translate(_DIGITS)
    n = to_number(value)
    if n is None:
        return None
    if had_percent or n > 1.0:
        return n / 100.0
    return n


def to_int(value: Any) -> Optional[int]:
    n = to_number(value)
    if n is None or abs(n - round(n)) > 1e-9:
        return None
    return int(round(n))


def without_accents(text: str) -> str:
    """Lower case, without accents or Arabic vowel marks."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.strip().casefold())
        if not unicodedata.combining(char)
    )


def _month_number(name: str) -> Optional[int]:
    name = without_accents(name)
    return next(
        (
            number
            for number, names in enumerate(_MONTH_NAMES, 1)
            if any(name == full or (len(name) >= 3 and full.startswith(name)) for full in names)
        ),
        None,
    )


def to_iso_date(value: Any) -> Optional[str]:
    """A full date as YYYY-MM-DD: ISO, "4 mars 2026", "March 4, 2026" or "31/12/2026".

    "03/04/2026" can be read in two ways, so it is not guessed.
    """
    if not isinstance(value, str):
        return None
    text = value.translate(_DIGITS).strip()
    if m := _ISO_DATE_RE.match(text):
        y, mo, d = map(int, m.groups())
    elif m := _NUMERIC_DATE_RE.match(text):
        d, mo, y = map(int, m.groups())
        if mo > 12:
            d, mo = mo, d
        elif d <= 12 and d != mo:
            return None
    elif m := _NAMED_DATE_RE.match(text):
        d, y = int(m[1] or m[4]), int(m[5])
        mo = _month_number(m[2] or m[3])
        if mo is None:
            return None
    else:
        return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def read_day_first(value: Any) -> Any:
    """Params with dates such as "05/03/2026" read as 5 March, as in French and Arabic."""
    if isinstance(value, dict):
        return {key: read_day_first(item) for key, item in value.items()}
    if isinstance(value, list):
        return [read_day_first(item) for item in value]
    if not isinstance(value, str):
        return value
    match = _NUMERIC_DATE_RE.match(value.translate(_DIGITS).strip())
    if not match:
        return value
    day, month, year = map(int, match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return value


def pick(params: dict, *keys: str) -> Any:
    """First non-None value among the given alias keys."""
    for k in keys:
        if k in params and params[k] is not None:
            return params[k]
    return None


# Backwards-compatible private alias — the existing pattern code and
# tests use `_pick`.
_pick = pick


def currency_fmt(currency: Any) -> Optional[str]:
    """Currency code ("USD", "MAD"…) → Excel number format string."""
    if not isinstance(currency, str) or not currency.strip():
        return None
    name = currency.strip()
    code = _CURRENCY_NAMES.get(name.casefold().rstrip("."), name.upper())
    return CURRENCY_SYMBOLS.get(code)


# Backwards-compatible private alias.
_currency_fmt = currency_fmt


def fmt_num(x: float) -> str:
    """Render a number compactly inside a formula (30.0 → "30")."""
    if x == int(x):
        return str(int(x))
    return repr(x)


# Backwards-compatible private alias.
_fmt_num = fmt_num


def key_number(
    cell: str, label: str, value: Any, number_format: Optional[str] = None, span: int = 1
) -> list:
    """The text blocks of a large figure with its label above it, two rows high."""
    column, row = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
    box = {"fill": "F3F6FA", "span": span, "align": "left"}
    figure = {"cell": f"{column}{int(row) + 1}", "text": value, "bold": True, "font_size": 16}
    return [
        {"cell": cell, "text": label, "font_size": 9, "font_color": "6B7280", "edge": "C9A227", **box},
        {**figure, "font_color": "16304F", "number_format": number_format, **box},
    ]


def next_month(year: int, month: int) -> Tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def first_of_next_month(today: Optional[date] = None) -> Tuple[int, int]:
    today = today or date.today()
    return next_month(today.year, today.month)


def col_letter(idx: int) -> str:
    """1-based column index → Excel column letters (1 → "A", 27 → "AA")."""
    s = ""
    n = int(idx)
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def distinct_names(names: Iterable[str]) -> List[str]:
    """Each name once, as first written. SUMIF and COUNTIF ignore capitals, so
    separate rows for "Food" and "food" would both show the total of the two."""
    first: Dict[str, str] = {}
    for name in names:
        first.setdefault(name.strip().lower(), name)
    return list(first.values())


def file_stem(name: str, kind: str, *same_kind: str) -> str:
    """A file name such as "rome_trip" that does not repeat what *name* already says.

    *same_kind*: other words for the kind of document, also in French and Arabic.
    """
    if not name:
        return kind
    plain = f"_{without_accents(name)}_"
    if any(f"_{without_accents(word)}_" in plain for word in (kind, *same_kind)):
        return name
    words = kind.split("_")
    for count in range(len(words) - 1, 0, -1):
        start = "_".join(words[:count])
        if plain.endswith(f"_{start}_"):  # "customer_survey" and "survey_results"
            return name + kind[len(start) :]
    return f"{name}_{kind}"


def monday_of(d: date) -> date:
    """The Monday of the week containing d (d itself when already Monday)."""
    return d - timedelta(days=d.weekday())


def next_monday(today: Optional[date] = None) -> date:
    """The Monday of NEXT week (never today)."""
    today = today or date.today()
    return today + timedelta(days=(7 - today.weekday()) or 7)


# Private aliases for the moved helpers.
_next_month = next_month
_first_of_next_month = first_of_next_month

__all__ = [
    "MONEY_FMT",
    "QTY_FMT",
    "MONTH_FMT",
    "PCT_FMT",
    "CURRENCY_SYMBOLS",
    "to_number",
    "to_rate",
    "to_int",
    "to_iso_date",
    "pick",
    "currency_fmt",
    "fmt_num",
    "next_month",
    "first_of_next_month",
    # private aliases (back-compat with the old excel_patterns module)
    "_pick",
    "_currency_fmt",
    "_fmt_num",
    "_next_month",
    "_first_of_next_month",
]

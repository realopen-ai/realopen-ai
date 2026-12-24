"""Find figures that a generated document has but its sources do not."""

import math
import re
from itertools import permutations

# Two digits or more, or any number with a unit. Counts such as "3 steps" and
# numbers inside names, versions and links are left out: they are rarely claims.
_CLAIM_RE = re.compile(
    r"(?<![\w.,/-])(?P<currency>[$€£¥]\s?)?"
    r"(?P<numbers>\d[\d,]*(?:\.\d+)?(?:\s?[–—-]\s?\d[\d,]*(?:\.\d+)?)?)"
    r"(?P<unit>\s?(?:[%$€£¥]|°[CF]?|percent\b|pour cent\b|(?:million|billion|trillion|milliard)s?\b"
    r"|(?:مليون|مليار)\b))?(?![\w/]|\.\d)"
)
LINK_RE = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")
# French and Arabic ways to write numbers: "1 200,50", "1.200.000", "١٢٫٥".
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪", "01234567890123456789.,%")
_GROUPS_RE = re.compile(
    r"(?<![\w.,/-])\d{1,3}(?:(?:[ \u00a0\u202f]\d{3})+|(?:\.\d{3}){2,})(?![\d.]|[ \u00a0\u202f]\d)"
)
_DECIMAL_COMMA_RE = re.compile(r"(?<![\d.,])(\d+(?:,\d{3})*),(?!\d{3}(?!\d))(?=\d+(?![\d,]))")
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
# How far from a calculated figure its two numbers may be, in characters.
_CALCULATION_REACH = 150
MAX_LISTED = 6


def _english_numbers(text: str) -> str:
    """The text with numbers written the English way, each at the same place."""
    text = text.translate(_DIGITS)
    text = _GROUPS_RE.sub(lambda match: re.sub(r"\D", ",", match[0]), text)
    return _DECIMAL_COMMA_RE.sub(r"\1.", text)


def _value(number: str) -> str:
    """"1,200.50" and "1200.5" are the same figure."""
    number = number.replace(",", "")
    return number.rstrip("0").rstrip(".") if "." in number else number


def _is_calculated(match: re.Match, given: set[str]) -> bool:
    """True when two source numbers next to the figure give it.

    "From 31 to 19 hours, a cut of 38%" is arithmetic, not an invention. Only
    nearby numbers count: with enough of them, some pair gives any figure.
    """
    figure = _value(match["numbers"])
    if not re.fullmatch(r"\d+(\.\d+)?", figure):
        return False
    text, start, end = match.string, match.start(), match.end()
    nearby = {
        _value(number[0])
        for number in _NUMBER_RE.finditer(text, max(0, start - _CALCULATION_REACH))
        if number.end() <= start or end <= number.start() < end + _CALCULATION_REACH
    }
    scale = 10 ** len(figure.partition(".")[2])
    is_percentage = (match["unit"] or "").strip() in ("%", "percent", "pour cent")
    for a, b in permutations(map(float, nearby & given), 2):
        results = [abs(a - b), a + b]
        if b:
            results += [100 * abs(a - b) / b, 100 * a / b] if is_percentage else [a / b]
        for result in results:
            # "over 38%" is right for 38.7, and so is "39%".
            shown = result * scale + 1e-6
            if round(float(figure) * scale) in (math.floor(shown), math.floor(shown + 0.5)):
                return True
    return False


def unsupported_figures(passages, known: str) -> list[str]:
    """Figures in (place, text) *passages* that do not come from *known*."""
    # Also as written: "12 345" may be two cells of a table.
    given = {
        _value(number)
        for text in (known, _english_numbers(known))
        for number in _NUMBER_RE.findall(text)
    }
    found = {}
    calculated = set()
    for place, text in passages:
        text = LINK_RE.sub(" ", text.replace("*", ""))
        for match in _CLAIM_RE.finditer(_english_numbers(text)):
            numbers = [_value(number) for number in re.split(r"\s?[–—-]\s?", match["numbers"])]
            written = text[match.start() : match.end()].strip()
            claim = match["currency"] or match["unit"] or len(max(numbers, key=len)) > 1
            if not claim or given.issuperset(numbers):
                continue
            if _is_calculated(match, given):
                calculated.add(written)
            else:
                found.setdefault(written, place)
    # A summary may give a result that is worked out elsewhere.
    return [
        f"{figure} ({place})" for figure, place in found.items() if figure not in calculated
    ]


def known_text(evidence, *texts) -> str:
    """Everything a writer was given, as one searchable text."""
    return "\n".join(
        [text or "" for text in texts]
        + [str(item.get("text", "")) for item in evidence or []]
    )


def figures_warning(missing: list[str]) -> str:
    more = len(missing) - MAX_LISTED
    return (
        "These figures are not in the sources and need checking: "
        + ", ".join(missing[:MAX_LISTED])
        + (f" and {more} more." if more > 0 else ".")
    )

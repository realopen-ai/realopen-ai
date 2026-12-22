"""Find figures that a generated document has but its sources do not."""

import math
import re
from itertools import permutations

# Two digits or more, or any number with a unit. Counts such as "3 steps" and
# numbers inside names and links are left out: they are rarely claims.
_CLAIM_RE = re.compile(
    r"(?<![\w.,/-])(?P<currency>[$€£¥]\s?)?"
    r"(?P<numbers>\d[\d,]*(?:\.\d+)?(?:\s?[–—-]\s?\d[\d,]*(?:\.\d+)?)?)"
    r"(?P<unit>\s?(?:%|°[CF]?|percent\b|(?:million|billion|trillion)\b))?(?![\w/])"
)
_LINK_RE = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
# How far from a calculated figure its two numbers may be, in characters.
_CALCULATION_REACH = 150
MAX_LISTED = 6


def _is_calculated(match: re.Match, given: set[str]) -> bool:
    """True when two source numbers next to the figure give it.

    "From 31 to 19 hours, a cut of 38%" is arithmetic, not an invention. Only
    nearby numbers count: with enough of them, some pair gives any figure.
    """
    figure = match["numbers"].replace(",", "")
    if not re.fullmatch(r"\d+(\.\d+)?", figure):
        return False
    text, start, end = match.string, match.start(), match.end()
    nearby = {
        number[0].replace(",", "")
        for number in _NUMBER_RE.finditer(text, max(0, start - _CALCULATION_REACH))
        if number.end() <= start or end <= number.start() < end + _CALCULATION_REACH
    }
    scale = 10 ** len(figure.partition(".")[2])
    is_percentage = (match["unit"] or "").strip() in ("%", "percent")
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
    given = {
        number.replace(",", "")
        for number in _NUMBER_RE.findall(known)
    }
    found = {}
    calculated = set()
    for place, text in passages:
        for match in _CLAIM_RE.finditer(_LINK_RE.sub(" ", text.replace("*", ""))):
            numbers = re.split(r"\s?[–—-]\s?", match["numbers"].replace(",", ""))
            claim = match["currency"] or match["unit"] or len(max(numbers, key=len)) > 1
            if not claim or given.issuperset(numbers):
                continue
            if _is_calculated(match, given):
                calculated.add(match[0].strip())
            else:
                found.setdefault(match[0].strip(), place)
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

"""Take out values that a model adds to the parameters of a template by itself."""

import re
from itertools import combinations
from typing import Any

from app.services.patterns.utils import (
    _BILLION_RE,
    _DIGITS,
    _MILLION_RE,
    _NUMBER_RE,
    _THOUSAND_RE,
    _parse_number,
    to_amount,
    to_number,
)

# Totals that a small model likes to make up from the other amounts.
_TOTALS = ("budget_total", "guest_count", "opening_balance")
_THOUSAND_WORD_RE = re.compile(r"\s*(?:thousand|mille|ألف|آلاف|الاف)(?!\w)", re.IGNORECASE)
_NUMBER_WORD_RE = re.compile(
    r"\b(?:hundred|thousand|dozen|cent|cents|mille|douzaine|مئة|مائة|مئتين|ألف|ألفين|آلاف)\b",
    re.IGNORECASE,
)
# Any currency at all: which one it is stays the model's reading.
_CURRENCY_RE = re.compile(
    r"[$€£¥₹₺₽₩₦₪฿₫₴]|(?-i:(?<![A-Za-z])[A-Z]{3}(?![A-Za-z]))"
    r"|(?<![^\W\d_])(?:dhs?|dirhams?|dollars?|bucks|euros?|pounds?|quid|livres? sterling|francs?|f?cfa|yens?|yuan|"
    r"rmb|rupees?|roupies?|rupiah|riyals?|rials?|dinars?|pesos?|reais|lira|liras|krona|kronor|"
    r"krone|kroner|zloty|złoty|forint|baht|shekels?|naira|shillings?|"
    r"eur|usd|gbp|mad|cad|chf|sar|aed|tnd|dzd|egp|xof|inr|jpy)(?![^\W\d_])"
    r"|درهم|دراهم|دولار|يورو|اورو|أورو|ريال|دينار|دنانير|جنيه|فرنك|ليرة|روبية",
    re.IGNORECASE,
)
# Three capitals that are no currency.
_NOT_CURRENCY = frozenset("TVA VAT PDF KPI CRM API ETF HTML SEO CEO CDI CDD TTC RSVP".split())


def _numbers(words: str) -> set[float]:
    text = words.translate(_DIGITS)
    found = set()
    for match in _NUMBER_RE.finditer(text):
        number = _parse_number(match[0])
        if number is None:
            continue
        found.add(number)
        for pattern, factor in (
            (_THOUSAND_RE, 1000),
            (_THOUSAND_WORD_RE, 1000),
            (_MILLION_RE, 1_000_000),
            (_BILLION_RE, 1_000_000_000),
        ):
            if pattern.match(text, match.end()):
                found.add(number * factor)
    return found


def _names_currency(words: str) -> bool:
    return any(
        not (len(match[0]) == 3 and match[0].isupper() and match[0] in _NOT_CURRENCY)
        for match in _CURRENCY_RE.finditer(words)
    )


def _grade_scale(params: dict, stated: set[float]) -> dict:
    """Grades out of 20 or 10 when they are that low and no other maximum is given."""
    assessments, students = params.get("assessments"), params.get("students")
    if not isinstance(assessments, list) or not isinstance(students, list) or 100 in stated:
        return params
    if not all(
        isinstance(item, dict) and to_number(item.get("max_score")) in (None, 100)
        for item in assessments
    ):
        return params
    scores = [
        score
        for student in students
        if isinstance(student, dict) and isinstance(student.get("scores"), list)
        for value in student["scores"]
        if (score := to_number(value)) is not None
    ]
    if len(scores) < 2 or max(scores) > 20:
        return params
    scale = 10 if max(scores) <= 10 else 20
    return {**params, "assessments": [{**item, "max_score": scale} for item in assessments]}


def drop_invented(pattern: str, params: dict[str, Any], words: str) -> dict[str, Any]:
    """*params* without totals and a currency that the request does not give."""
    result = dict(params)
    stated = _numbers(words)
    if not _NUMBER_WORD_RE.search(words):
        products = {round(a * b, 2) for a, b in combinations(stated, 2)}
        for key in _TOTALS:
            number = to_amount(result.get(key))
            if number and number not in stated and round(number, 2) not in products:
                result[key] = None
    if result.get("currency") and not _names_currency(words):
        result["currency"] = None
    return _grade_scale(result, stated) if pattern == "gradebook" else result

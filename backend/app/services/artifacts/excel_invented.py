"""Take out values that a model adds to the parameters of a template by itself."""

import re
from itertools import combinations
from typing import Any, Iterator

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

_THOUSAND_WORD_RE = re.compile(r"\s*(?:thousand|mille|ألف|آلاف|الاف)(?!\w)", re.IGNORECASE)
_NUMBER_WORD_RE = re.compile(
    r"\b(?:hundred|thousand|dozen|cent|cents|mille|douzaine|مئة|مائة|مئتين|ألف|ألفين|آلاف)\b",
    re.IGNORECASE,
)
_NO_NAME_RE = re.compile(r"[\d\s.,]+|unknown|n/?a|tbd|inconnue?|غير معروف", re.IGNORECASE)
_BUDGET_RE = re.compile(
    r"budget|total|max|limit|spend|afford|cap\b|under|up to|within|dépens|dispos|enveloppe|moins de"
    r"|plafond|\beach\b|per (?:guest|person|head)|par (?:personne|invité|tête)|ميزانية|الميزانية|إجمالي|حد أقصى|أقصى|لا يتجاوز",
    re.IGNORECASE,
)
# "14, 16 and 12"
_SCORES = r"\d+(?:\.\d+)?(?:\s*(?:,|;|&|and|et|و|،)\s*(?:and|et|و)?\s*\d+(?:\.\d+)?)*"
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


def _read_numbers(text: str) -> Iterator[tuple[re.Match, set[float]]]:
    """Each number of *text* with what it can mean: "4k" is 4 or 4000."""
    for match in _NUMBER_RE.finditer(text):
        number = _parse_number(match[0])
        if number is None:
            continue
        found = {number}
        for pattern, factor in (
            (_THOUSAND_RE, 1000),
            (_THOUSAND_WORD_RE, 1000),
            (_MILLION_RE, 1_000_000),
            (_BILLION_RE, 1_000_000_000),
        ):
            if pattern.match(text, match.end()):
                found.add(number * factor)
        yield match, found


def _numbers(words: str) -> set[float]:
    return {number for _, found in _read_numbers(words.translate(_DIGITS)) for number in found}


def _all_numbers(value: Any) -> set[float]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return {number for item in value for number in _all_numbers(item)}
    if isinstance(value, str):
        return {abs(number) for number in _numbers(value)}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {abs(float(value))}
    return set()


def lost_amounts(params: dict[str, Any], words: str) -> list[str]:
    """The larger numbers of a request that *params* do not hold: "catering 4000"."""
    kept = _all_numbers(params)
    text = words.translate(_DIGITS)
    lost: dict[str, None] = {}
    for match, found in _read_numbers(text):
        found = {abs(number) for number in found}
        # Small numbers are often counts or days, which templates turn into dates.
        if max(found) < 100 or found & kept or any(1900 <= number <= 2100 for number in found):
            continue
        before = re.search(r"(?:[^\W\d_][\w'’-]*[ \t]+){0,2}$", text[: match.start()])
        lost[f"{before[0] if before else ''}{match[0]}".strip()] = None
    return list(lost)


def _names_currency(words: str) -> bool:
    return any(
        not (len(match[0]) == 3 and match[0].isupper() and match[0] in _NOT_CURRENCY)
        for match in _CURRENCY_RE.finditer(words)
    )


def _without_empty_assessments(params: dict, words: str) -> dict:
    """Without the assessments that nobody has a score for and the request does not name."""
    assessments, students = params.get("assessments"), params["students"]
    rows = [student.get("scores") if isinstance(student, dict) else None for student in students]
    if not isinstance(assessments, list) or not all(
        isinstance(row, list) and len(row) == len(assessments) for row in rows
    ):
        return params
    used = [
        index
        for index, item in enumerate(assessments)
        if any(row[index] is not None for row in rows)
        or not isinstance(item, dict)
        or str(item.get("name") or "").casefold() in words.casefold()
    ]
    if not any(score is not None for row in rows for score in row):
        return params
    return {
        **params,
        "assessments": [assessments[index] for index in used],
        "students": [
            {**student, "scores": [student["scores"][index] for index in used]}
            for student in students
        ],
    }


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


def _listed_scores(students: list, words: str) -> list:
    """The scores after each name, when the model gave the names but no score at all."""
    if any(
        not isinstance(student, dict)
        or not isinstance(student.get("scores"), list)
        or not str(student.get("name") or "").strip()
        or any(score is not None for score in student["scores"])
        for student in students
    ):
        return students
    text = words.translate(_DIGITS)
    filled = []
    for student in students:
        name = re.escape(str(student["name"]).strip())
        found = re.search(rf"(?<!\w){name}\s*:?\s*({_SCORES})(?![\w/%])", text, re.IGNORECASE)
        scores = [float(score) for score in re.findall(r"\d+(?:\.\d+)?", found[1])] if found else []
        if not scores or len(scores) != len(student["scores"]):
            return students
        filled.append({**student, "scores": scores})
    return filled


def _without_number_names(params: dict) -> dict:
    """An event whose venue and vendors are not named after their price."""

    def named(value: Any) -> Any:
        return None if isinstance(value, str) and _NO_NAME_RE.fullmatch(value) else value

    vendors = params.get("vendors")
    if isinstance(vendors, list):
        vendors = [
            {**vendor, "name": named(vendor.get("name")) or vendor.get("category")}
            if isinstance(vendor, dict)
            else vendor
            for vendor in vendors
        ]
    return {**params, "venue": named(params.get("venue")), "vendors": vendors}


def drop_invented(pattern: str, params: dict[str, Any], words: str) -> dict[str, Any]:
    """*params* without a budget and a currency that the request does not give."""
    result = dict(params)
    stated = _numbers(words)
    if result.get("budget_total") and not _NUMBER_WORD_RE.search(words):
        # A small model likes to make up a budget from the other amounts.
        budget = to_amount(result.get("budget_total"))
        products = {round(a * b, 2) for a, b in combinations(stated, 2)}
        if budget and (
            not _BUDGET_RE.search(words)
            or (budget not in stated and round(budget, 2) not in products)
        ):
            result["budget_total"] = None
    if result.get("currency") and not _names_currency(words):
        result["currency"] = None
    if pattern == "event_planner":
        return _without_number_names(result)
    if pattern == "gradebook" and isinstance(result.get("students"), list):
        result["students"] = _listed_scores(result["students"], words)
        result = _without_empty_assessments(result, words)
        return _grade_scale(result, stated)
    return result

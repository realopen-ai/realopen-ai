"""Write template workbooks in the language of the request.

The templates are built in English. Their fixed texts are replaced afterwards,
together with the sheet names and values that the formulas refer to, so the
calculations stay the same.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterator, Optional, Set

from app.services.artifacts.excel_labels import (
    CATEGORIES,
    CHOICE_WORDS,
    CHOICES,
    DAYS,
    FILENAMES,
    FORMULA_TEXTS,
    LABELS,
    MONTHS,
    NOTES,
    PATTERN_CHOICES,
    SHEETS,
    TRANSLATED_PATTERNS,
    VARIABLE_LABELS,
)

_LANGUAGES = {"fr": 0, "ar": 1}
_FRENCH_RE = re.compile(
    r"\b(?:au|aux|avec|chaque|dans|de|des|du|en|et|je|la|le|les|ma|mes|moi|mois|mon|"
    r"mensuel|par|pour|sur|un|une)\b|\b(?:d|l|j|qu)['’]",
    re.IGNORECASE,
)
_ENGLISH_RE = re.compile(
    r"\b(?:a|an|and|at|each|for|from|in|is|me|month|my|of|on|per|the|to|with)\b", re.IGNORECASE
)
_ARABIC_RE = re.compile(r"[\u0620-\u064a]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ÿ]")

_FORMULA_RE = re.compile(r"=|(?:AND|OR|NOT|IF|ISNUMBER)\(")
_FORMULA_KEYS = {"values_range", "categories_range", "source_range"}
# Settings, not text the user reads.
_SKIPPED_KEYS = {"type", "operator", "number_format", "error_style", "start_cell", "cell", "range"}
_SHEET_REF_RE = re.compile(
    r"'(" + "|".join(SHEETS) + r")'!|(?<![\w'.])(" + "|".join(SHEETS) + r")!"
)
_MONTH_RE = re.compile(rf"({'|'.join(MONTHS)}) (\d{{4}})")
_DAY_RE = re.compile(rf"({'|'.join(DAYS)}) (\d\d?) ({'|'.join(MONTHS)})")
_STRING_RE = re.compile(r'"((?:[^"]|"")*)"')


def request_language(text: str) -> str:
    """The language of a request: "ar", "fr", or "en" when unsure."""
    if len(_ARABIC_RE.findall(text)) > len(_LATIN_RE.findall(text)):
        return "ar"
    french = len(_FRENCH_RE.findall(text))
    return "fr" if french >= 2 and french > len(_ENGLISH_RE.findall(text)) else "en"


def is_arabic(text: Any) -> bool:
    return isinstance(text, str) and bool(_ARABIC_RE.search(text))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value.strip()
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


class _Translator:
    def __init__(self, language: str, own_words: Set[str], pattern: str = ""):
        self.choices = {**CHOICES, **PATTERN_CHOICES.get(pattern, {})}
        self.index = _LANGUAGES[language]
        self.french = language == "fr"
        self.own_words = own_words

    def formula(self, text: str) -> str:
        texts = {**self.choices, **FORMULA_TEXTS}

        def literal(match: re.Match) -> str:
            pair = texts.get(match[1])
            return f'"{pair[self.index]}"' if pair else match[0]

        def sheet(match: re.Match) -> str:
            return f"'{SHEETS[match[1] or match[2]][self.index]}'!"

        return _SHEET_REF_RE.sub(sheet, _STRING_RE.sub(literal, text))

    def file_month(self, start: str):
        # Full names after short ones ("Dec"), so that the full ones are kept.
        names = sorted(MONTHS, key=len)
        months = {name[:3].lower(): MONTHS[name][self.index] for name in names}
        return lambda match: f"{start}_{months[match[1]]}"

    def month(self, text: str) -> str:
        month = _MONTH_RE.fullmatch(text)
        return f"{MONTHS[month[1]][self.index]} {month[2]}" if month else text

    def text(self, text: str) -> str:
        if text in self.choices:
            return self.choices[text][self.index]
        if text.strip() in self.own_words:
            return text  # The user's words, even when they match a label.
        pair = LABELS.get(text) or SHEETS.get(text)
        if pair:
            return pair[self.index]
        day = _DAY_RE.fullmatch(text)
        if day:
            return f"{DAYS[day[1]][self.index]} {day[2]} {MONTHS[day[3]][self.index]}"
        if _MONTH_RE.fullmatch(text):
            return self.month(text)
        for pattern, pair in VARIABLE_LABELS:
            match = re.fullmatch(pattern, text)
            if match:
                # Unlike expand(), this also translates "December 2026".
                parts = [self.month(part or "") for part in match.groups()]
                return re.sub(r"\\(\d)", lambda ref: parts[int(ref[1]) - 1], pair[self.index])
        for start, end, pair in NOTES:
            first = text.find(start)
            last = text.find(end, first) if first >= 0 else -1
            if last >= 0:
                text = text[:first] + pair[self.index] + text[last + len(end) :]
        return text

    def apply(self, value: Any, key: Optional[str] = None) -> Any:
        if isinstance(value, dict):
            return {k: self.apply(v, k) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.apply(item, key) for item in value]
        if not isinstance(value, str) or key in _SKIPPED_KEYS:
            return value
        if key == "filename":
            if not self.french:
                return value
            name = FILENAMES.get(value) or re.sub(r"^invoice_", "facture_", value)
            name = re.sub(r"^leave_tracker_", "suivi_des_conges_", name)
            name = re.sub(r"^habit_tracker_([a-z]{3})", self.file_month("suivi_des_habitudes"), name)
            name = re.sub(r"^meal_planner_", "menu_de_la_semaine_", name)
            name = re.sub(r"^content_calendar_([a-z]{3})", self.file_month("calendrier_editorial"), name)
            name = re.sub(r"^(.+)_gradebook\.xlsx$", r"notes_\1.xlsx", name)
            name = re.sub(r"^(.+)_survey_results\.xlsx$", r"resultats_\1.xlsx", name)
            name = re.sub(r"^(.+)_trip\.xlsx$", r"voyage_\1.xlsx", name)
            name = re.sub(r"_event_plan\.xlsx$", "_evenement.xlsx", name)
            return re.sub(r"_?expense_split\.xlsx$", "_depenses_partagees.xlsx", name).lstrip("_")
        if key in _FORMULA_KEYS or _FORMULA_RE.match(value):
            return self.formula(value)
        return self.text(value)


def _simplified(text: str) -> str:
    """Lower case, without accents, vowel marks or typographic apostrophes."""
    text = unicodedata.normalize("NFKD", text.strip().casefold().replace("’", "'"))
    return "".join(char for char in text if not unicodedata.combining(char))


_CHOICE_WORDS = {
    (key, word): choice
    for keys, choices in CHOICE_WORDS.items()
    for key in keys
    for choice, words in choices.items()
    for word in words
}


def english_choices(value: Any) -> Any:
    """Params with French and Arabic choices as the English words templates expect."""
    if isinstance(value, list):
        return [english_choices(item) for item in value]
    if not isinstance(value, dict):
        return value
    return {
        key: _CHOICE_WORDS.get((key, _simplified(item)), item)
        if isinstance(item, str)
        else [_CHOICE_WORDS.get((key, _simplified(name)), name) for name in item]
        if isinstance(item, list) and item and all(isinstance(name, str) for name in item)
        else english_choices(item)
        for key, item in value.items()
    }


_CATEGORY_KEYS = {"category", "categories", "location", "locations", "type"}


def _known_category(text: str, language: str, request: str) -> str:
    name = text.strip()
    known = CATEGORIES.get(name.casefold())
    if not known or re.search(rf"\b{re.escape(name)}\b", request, re.IGNORECASE):
        return text
    word = known[_LANGUAGES[language]]
    return word[0].upper() + word[1:] if name[0].isupper() else word


def translate_categories(value: Any, language: str, request: str) -> Any:
    """Params with common English categories translated, unless the user wrote them."""
    if language not in _LANGUAGES:
        return value
    if isinstance(value, list):
        return [translate_categories(item, language, request) for item in value]
    if not isinstance(value, dict):
        return value
    return {
        key: _known_category(item, language, request)
        if key in _CATEGORY_KEYS and isinstance(item, str)
        else [
            _known_category(name, language, request) if isinstance(name, str) else name
            for name in item
        ]
        if key in _CATEGORY_KEYS and isinstance(item, list)
        else translate_categories(item, language, request)
        for key, item in value.items()
    }


def translate_template(spec: dict, pattern: str, language: str, params: dict) -> dict:
    """A normalized template spec in the given language, when it has a translation."""
    if language not in _LANGUAGES or pattern not in TRANSLATED_PATTERNS:
        return spec
    return _Translator(language, set(_strings(params)), pattern).apply(spec)

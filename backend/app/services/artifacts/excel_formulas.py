"""Correct formula mistakes that have only one possible meaning.

French function names, ";" separators and slightly wrong sheet names. Anything
else is left alone and reported: a guessed correction could replace a visible
error with a wrong number.
"""

from __future__ import annotations

import re
from difflib import get_close_matches
from typing import Dict, List

_FRENCH_FUNCTIONS = {
    "SOMME": "SUM",
    "SOMME.SI": "SUMIF",
    "SOMME.SI.ENS": "SUMIFS",
    "SOMMEPROD": "SUMPRODUCT",
    "PRODUIT": "PRODUCT",
    "MOYENNE": "AVERAGE",
    "MOYENNE.SI": "AVERAGEIF",
    "NB": "COUNT",
    "NBVAL": "COUNTA",
    "NB.VIDE": "COUNTBLANK",
    "NB.SI": "COUNTIF",
    "NB.SI.ENS": "COUNTIFS",
    "SI": "IF",
    "SIERREUR": "IFERROR",
    "ET": "AND",
    "OU": "OR",
    "NON": "NOT",
    "ESTVIDE": "ISBLANK",
    "ARRONDI": "ROUND",
    "ARRONDI.SUP": "ROUNDUP",
    "ARRONDI.INF": "ROUNDDOWN",
    "ENT": "INT",
    "RACINE": "SQRT",
    "PUISSANCE": "POWER",
    "MEDIANE": "MEDIAN",
    "RANG": "RANK",
    "RECHERCHEV": "VLOOKUP",
    "RECHERCHEH": "HLOOKUP",
    "EQUIV": "MATCH",
    "AUJOURDHUI": "TODAY",
    "MAINTENANT": "NOW",
    "ANNEE": "YEAR",
    "MOIS": "MONTH",
    "JOUR": "DAY",
    "CONCATENER": "CONCATENATE",
    "TEXTE": "TEXT",
    "VPM": "PMT",
}
_FUNCTION_RE = re.compile(r"(?<![\w.])([A-Z][A-Z.]*)(?=\()", re.IGNORECASE)
_SHEET_RE = re.compile(r"(?:'((?:[^']|'')+)'|([^\W\d][\w.]*))!")
# Text in double quotes and sheet names in single quotes.
_QUOTED_RE = re.compile(r"(\"[^\"]*\"|'(?:[^']|'')*')")


def _key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).casefold()


def correct_sheet_names(text: str, names: List[str]) -> str:
    """Point references to an unknown sheet at the one it must mean."""
    known = {name.casefold() for name in names}
    keys: Dict[str, str] = {_key(name): name for name in names}

    def fix(m: "re.Match") -> str:
        name = (m[1] or m[2]).replace("''", "'")
        if name.casefold() in known:
            return m[0]
        key = _key(name)
        digits = re.sub(r"\D", "", key)  # "2024" is not a misspelled "2025"
        same = [k for k in keys if re.sub(r"\D", "", k) == digits]
        close = get_close_matches(key, same, n=2, cutoff=0.85)
        if len(close) != 1:
            return m[0]
        return "'" + keys[close[0]].replace("'", "''") + "'!"

    parts = re.split(r'("[^"]*")', text)
    return "".join(p if i % 2 else _SHEET_RE.sub(fix, p) for i, p in enumerate(parts))


def correct_formula(formula: str, names: List[str]) -> str:
    """Correct function names, separators and sheet names of one formula."""

    def fix(m: "re.Match") -> str:
        return _FRENCH_FUNCTIONS.get(m[1].upper(), m[1])

    parts = _QUOTED_RE.split(formula)
    # Inside braces ";" separates the rows of a constant array.
    separators = not any("{" in part for part in parts[::2])
    for i in range(0, len(parts), 2):
        parts[i] = _FUNCTION_RE.sub(fix, parts[i])
        if separators:
            parts[i] = parts[i].replace(";", ",")
    return correct_sheet_names("".join(parts), names)

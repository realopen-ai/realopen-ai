"""Correct formula mistakes that have only one possible meaning.

French function names, ";" separators and slightly wrong sheet names. Anything
else is left alone and reported: a guessed correction could replace a visible
error with a wrong number.
"""

from __future__ import annotations

import re
from difflib import get_close_matches
from typing import Dict, List, Optional, Tuple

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


_SHARE_HEADER_RE = re.compile(
    r"%|\b(?:share|percent(?:age)?|proportion|weight|part|pourcentage|poids|r[ée]partition)\b"
    r"|الحصة|حصة|النسبة|نسبة",
    re.IGNORECASE,
)
# Percentages that do not compare a row with the total of the table.
_OTHER_PERCENTAGE_RE = re.compile(
    r"\b(?:growth|change|margin|markup|rate|discount|tax|vat|yield|return|progress|completed?|"
    r"croissance|[ée]volution|variation|marge|taux|remise|tva|rendement|avancement)\b"
    r"|نمو|تغير|هامش|معدل|خصم|ضريبة|إنجاز",
    re.IGNORECASE,
)
# "=B3:D3*100/300": cells added up without SUM, over a number typed by the model.
_BARE_SHARE_RE = re.compile(
    r"^=\s*\(?\s*([A-Z]{1,3})(\d+):([A-Z]{1,3})(\d+)\s*\)?\s*"
    r"(?:\*\s*100\s*)?/\s*\d+(?:\.\d+)?\s*(?:\*\s*100\s*)?$",
    re.IGNORECASE,
)


def share_of_total(
    header: str, formulas: List[object], first: int
) -> Optional[Tuple[str, str, List[str]]]:
    """Correct a column of shares that Excel cannot calculate.

    Gives the first and last column added up and the new formulas, which are
    fractions of 1. None unless every row adds up the same cells of its own
    row. The typed total is not used: without a SUM it is a guess as well.
    """
    if not _SHARE_HEADER_RE.search(header) or _OTHER_PERCENTAGE_RE.search(header):
        return None
    if len(formulas) < 2:
        return None
    columns = set()
    for row, formula in enumerate(formulas, first):
        match = isinstance(formula, str) and _BARE_SHARE_RE.match(formula.replace("$", ""))
        if not match or int(match[2]) != row or int(match[4]) != row:
            return None
        columns.add((match[1].upper(), match[3].upper()))
    if len(columns) != 1:
        return None
    left, right = columns.pop()
    last = first + len(formulas) - 1
    total = f"SUM(${left}${first}:${right}${last})"
    rows = range(first, last + 1)
    return left, right, [f"=SUM(${left}{row}:${right}{row})/{total}" for row in rows]

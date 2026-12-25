"""The language to search in, taken from the words of the query."""

import re

_ARABIC = re.compile(r"[\u0621-\u064a]")
_FRENCH = re.compile(
    r"\b(?:pourquoi|combien|quel(?:le)?s?|meilleure?s?|horaires?|dans|avec|recettes?"
    r"|météo|aujourd['’]hui)\b|[àâçèêëîïôùûœ]",
    re.IGNORECASE,
)
# Also found in English searches ("Grand Prix", "Des Moines"): two are needed.
_FRENCH_HINT = re.compile(
    r"\b(?:le|les|des|du|une|est|sont|pour|sur|au|aux|et|comment|prix)\b|\b[ldnj]['’](?=\w)",
    re.IGNORECASE,
)


def query_language(query: str) -> str:
    """ "ar", "fr" or "en"; "auto" lets SearXNG decide for other alphabets."""
    if _ARABIC.search(query):
        return "ar"
    if _FRENCH.search(query) or len(_FRENCH_HINT.findall(query)) > 1:
        return "fr"
    return "en" if query.isascii() else "auto"

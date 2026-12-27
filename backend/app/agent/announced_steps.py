"""Notice a reply that ends with the next step instead of doing it.

Small models write "I'll search your documents." and stop there, without a tool call.
"""

import re

_FIRST = (
    r"(?:(?:now|first|next|so|then|okay|ok|sure|great|to (?:do|answer) (?:this|that|your question)|"
    r"d'abord|ensuite|maintenant|bien s[ûu]r|pour (?:cela|r[ée]pondre à votre question)|حسنا|الآن|أولا)"
    r"\s*[,،:!]?\s*)*"
)
_STEP = re.compile(
    rf"^\W*{_FIRST}(?:"
    r"(?:i['’]ll|i will|i['’]m going to|i am going to|i need to|let me|let['’]s)\s+"
    r"(?:(?:now|first|also|start by|quickly|go ahead and|use the \S+ tool to)\s+)*"
    r"(?:search|look (?:up|for|at|into|through)|query|run|execute|check|read|extract|fetch|"
    r"retrieve|calculate|compute|generate|create|find|get|load|open|analy[sz]e|gather)(?:ing)?\b"
    r"|(?:je vais|laissez-moi|permettez-moi de|je dois)\s+"
    r"(?:(?:maintenant|d'abord|aussi|commencer par|utiliser l'outil \S+ pour)\s+)*"
    r"(?:rechercher|chercher|interroger|ex[ée]cuter|v[ée]rifier|lire|extraire|r[ée]cup[ée]rer|"
    r"calculer|g[ée]n[ée]rer|cr[ée]er|trouver|consulter|analyser|lancer)\b"
    r"|(?:ex[ée]cutons|v[ée]rifions|cherchons|recherchons|interrogeons|lan[çc]ons|calculons)\b"
    r"|(?:سأقوم|سأبحث|سأستخرج|سأستعلم|سأنشئ|سأتحقق|سأحسب|سأقرأ|سوف (?:أبحث|أقوم|أستخرج|أتحقق)|"
    r"دعني (?:أبحث|أتحقق|أستخرج|أقرأ|أحسب))"
    r")",
    re.IGNORECASE,
)
# It waits for the user, or speaks of another time.
_LATER = re.compile(
    r"\b(?:if|once|whenever|when you|after you|as soon as|until|next time|from now on|later|"
    r"si|d[èe]s que|quand|lorsque|apr[èe]s que|plus tard|d[ée]sormais)\b"
    r"|إذا|عندما|بمجرد|بعد أن|لاحقا",
    re.IGNORECASE,
)
_CODE = re.compile(r"```.*?(?:```|$)", re.DOTALL)
_MAX_REPLY = 1500


def ends_with_a_step(reply: str) -> bool:
    """Whether the last sentence says what will be done next, and nothing follows."""
    text = _CODE.sub("\n", reply).strip()
    if not text or len(text) > _MAX_REPLY:
        return False
    # "…results.I'll search": two rounds are joined without a space.
    last = re.split(r"(?<=[.!?؟:])\s+|(?<=[.!?])(?=[A-ZÀ-Ý])|\n+", text)[-1].strip()
    if last.endswith(("?", "؟")) or len(last.split()) < 3:
        return False
    return bool(_STEP.search(last)) and not _LATER.search(last)

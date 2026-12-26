"""Notice a reply that speaks of a finished file which no tool has made.

Small models read the documents for an Excel file and then say that it is ready,
without calling the tool that writes it.
"""

import re
from typing import Collection, Optional

from app.services.artifacts.excel_translate import request_language

_KINDS = {
    "use_excel_gen": r"excel|xlsx|spreadsheet|workbook|classeur|tableur|[إا]كسل",
    "use_pptx_gen": r"pptx|power ?point|بوربوينت",
}
_ASKS = re.compile(
    r"\b(?:make|create|put|generate|export|build|save|write|turn|convert|"
    r"mets|met(?:s|tez|tre)|cr[ée]e[rz]?|cr[ée]er|fai[st]|faire|g[ée]n[èée]re[rz]?|exporte[rz]?)\b"
    r"|[أا]نش[ئي]|ضع|اصنع|صد[ّ]?ر",
    re.IGNORECASE,
)
# "Where is the file you made?" and "How do I create one?" ask for no file.
_ABOUT = re.compile(
    r"^\W*(?:where|how|what|why|when|which|did|have|o[ùu]|comment|pourquoi|quand|quel\w*|as-tu|"
    r"[أا]ين|كيف|لماذا|متى|هل)\b",
    re.IGNORECASE,
)
_DONE = re.compile(
    r"\b(?:created|generated|saved|exported|ready|prepared|made|available for download|"
    r"cr[ée]{2}s?|g[ée]n[ée]r[ée]s?|enregistr[ée]s?|export[ée]s?|pr[êe]te?s?|disponible)\b"
    r"|تم|جاهز",
    re.IGNORECASE,
)
_NOT_DONE = re.compile(
    r"\b(?:not|cannot|unable|once|will|would|(?:can|could|may|must|should) be|if|pas|impossible|sera|serait|si|(?:peut|doit) [êe]tre)\b"
    r"|n['’]t\b|['’]ll\b|لم|لن|يمكن|سوف",
    re.IGNORECASE,
)


def claimed_file_tool(
    request: str, reply: str, available: Collection[str], attempted: Collection[str]
) -> Optional[str]:
    """The tool that makes the file which the reply only claims to have made."""
    if _ABOUT.search(request) or not _ASKS.search(request):
        return None
    for tool, kind in _KINDS.items():
        if tool not in available or tool in attempted or not re.search(kind, request, re.I):
            continue
        for sentence in re.split(r"(?<=[.!?؟])\s+|(?<=[.!?])(?=[A-ZÀ-Ý])|\n+", reply):
            if (
                re.search(kind, sentence, re.IGNORECASE)
                and _DONE.search(sentence)
                and not _NOT_DONE.search(sentence)
            ):
                return tool
    return None


def not_made_notice(request: str) -> str:
    """What the user reads when the model claims the file a second time."""
    return {
        "fr": "**Aucun fichier n'a été créé.** Redemandez-le pour réessayer.",
        "ar": "**لم يتم إنشاء أي ملف.** اطلبه مرة أخرى لإعادة المحاولة.",
    }.get(request_language(request), "**No file was made.** Ask for it again to retry.")

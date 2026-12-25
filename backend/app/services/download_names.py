"""Names of downloaded files, in any language."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

_FILE_TYPES = re.compile(
    r"\.(pdf|docx?|pptx?|xlsx?|md|markdown|txt|csv|tsv|html?|json)$", re.IGNORECASE
)


def download_name(title: str | None, suffix: str) -> str:
    """The title with the extension of the file: "Budget v1.2" stays whole."""
    return (_FILE_TYPES.sub("", (title or "").strip()).strip() or "report") + suffix


def media_stem(name: str) -> str:
    """Up to 60 lowercase letters and digits of any language, joined by hyphens."""
    # A Mac writes "é" as "e" and an accent. Arabic vowel marks are left out.
    text = unicodedata.normalize("NFC", name).lower()
    text = "".join(char for char in text if not unicodedata.category(char).startswith("M"))
    return re.sub(r"[\W_]+", "-", text).strip("-")[:60].rstrip("-")


def attachment(filename: str) -> dict[str, str]:
    """Header that saves a response under this name. Headers only hold Latin letters."""
    encoded = quote(filename, safe="")
    name = f'filename="{filename}"' if encoded == filename else f"filename*=UTF-8''{encoded}"
    return {"Content-Disposition": f"attachment; {name}"}

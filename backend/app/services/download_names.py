"""Names of downloaded files, in any language."""

from __future__ import annotations

import re
from urllib.parse import quote

_FILE_TYPES = re.compile(
    r"\.(pdf|docx?|pptx?|xlsx?|md|markdown|txt|csv|tsv|html?|json)$", re.IGNORECASE
)


def download_name(title: str | None, suffix: str) -> str:
    """The title with the extension of the file: "Budget v1.2" stays whole."""
    return (_FILE_TYPES.sub("", (title or "").strip()).strip() or "report") + suffix


def attachment(filename: str) -> dict[str, str]:
    """Header that saves a response under this name. Headers only hold Latin letters."""
    encoded = quote(filename, safe="")
    name = f'filename="{filename}"' if encoded == filename else f"filename*=UTF-8''{encoded}"
    return {"Content-Disposition": f"attachment; {name}"}

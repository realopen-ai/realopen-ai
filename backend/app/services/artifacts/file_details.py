"""Title and dates stored inside generated Office files."""

from __future__ import annotations

import re
from datetime import datetime, timezone

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def set_file_details(properties, title: str) -> None:
    """Replace the author, date and comment of the library that wrote the file."""
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    # Office files hold at most 255 characters here.
    properties.title = _CONTROL.sub(" ", title or "").strip()[:255]
    properties.created = properties.modified = now
    if hasattr(properties, "creator"):  # openpyxl
        properties.creator = ""
        return
    properties.author = properties.last_modified_by = properties.comments = ""

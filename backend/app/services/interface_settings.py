"""The choices of the interface that the server needs too."""

import json

from app.db.models import AppState

STATE_KEY = "interface.settings"


async def saved_interface_settings(db) -> dict | None:
    row = await db.get(AppState, STATE_KEY)
    try:
        saved = json.loads(row.value) if row else None
    except (TypeError, ValueError):
        return None
    return saved if isinstance(saved, dict) else None


async def interface_language(db) -> str:
    return (await saved_interface_settings(db) or {}).get("language") or "en"

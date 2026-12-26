"""The latest theme, language and similar choices, for browsers without their own."""

from datetime import datetime, timezone
import json
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppState
from app.db.session import get_db

router = APIRouter()
STATE_KEY = "interface.settings"

# The interface knows the values and ignores those it does not have.
Choice = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,20}$")]


class InterfaceSettings(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    appearance: Choice
    contrast: Choice
    accentColor: Choice
    language: Choice
    speechLanguage: Choice
    fontSize: Choice
    notifyDeepSearch: bool
    completionSound: bool
    browserCompletionNotifications: bool
    inAppCompletionNotifications: bool


@router.get("/interface-settings")
async def interface_settings(db: AsyncSession = Depends(get_db)) -> dict:
    row = await db.get(AppState, STATE_KEY)
    try:
        return {"settings": json.loads(row.value) if row else None}
    except (TypeError, ValueError):
        return {"settings": None}


@router.put("/interface-settings", status_code=204)
async def save_interface_settings(
    choices: InterfaceSettings, db: AsyncSession = Depends(get_db)
) -> None:
    values = {
        "value": choices.model_dump_json(),
        "updated_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    statement = insert(AppState).values(key=STATE_KEY, **values)
    await db.execute(statement.on_conflict_do_update(index_elements=[AppState.key], set_=values))
    await db.commit()

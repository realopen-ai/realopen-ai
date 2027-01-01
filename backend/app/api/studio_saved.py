"""Studio drafts and converter presets, the same in every browser."""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppState
from app.db.session import get_db

router = APIRouter(prefix="/studio/saved")

Name = Literal["image-draft", "video-draft", "speech-draft", "converter-presets"]
MAX_BYTES = 64 * 1024


class Saved(BaseModel):
    # The interface checks what it reads, as it does for its own storage.
    value: Any


def _key(name: str) -> str:
    return f"studio.{name}"


@router.get("/{name}")
async def saved(name: Name, db: AsyncSession = Depends(get_db)) -> dict:
    """What was saved last, with a version that changes each time."""
    row = await db.get(AppState, _key(name))
    return json.loads(row.value) if row else {"value": None, "version": None}


@router.put("/{name}")
async def save(name: Name, body: Saved, db: AsyncSession = Depends(get_db)) -> dict:
    version = uuid.uuid4().hex
    text = json.dumps({"value": body.value, "version": version})
    if len(text) > MAX_BYTES:
        raise HTTPException(413, "This is too large to keep")
    values = {"value": text, "updated_at": datetime.now(timezone.utc).replace(tzinfo=None)}
    statement = insert(AppState).values(key=_key(name), **values)
    await db.execute(statement.on_conflict_do_update(index_elements=[AppState.key], set_=values))
    await db.commit()
    return {"version": version}

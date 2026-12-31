"""Asks the user before a protected action runs.

The answer waits in memory only: when the app stops, the action never runs.
"""

import asyncio
import hashlib
import json
import logging
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from weakref import WeakValueDictionary

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import AppState
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)

WAIT_SECONDS = 1800
ALWAYS_PREFIX = "approval.always."
# Joiners belong to normal Arabic, Persian and emoji text.
_JOINERS = "\u200c\u200d"


@dataclass(frozen=True)
class Approval:
    """What the user is asked to allow."""

    service: str
    action: str
    # Identifies the action for "Always allow". It has to change whenever the
    # action itself does, so that the user is asked again.
    key: str


@dataclass(eq=False)
class Question:
    approval: Approval
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    answer: asyncio.Future = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


# Weak: the question of an answer that ended is gone with it.
_waiting: WeakValueDictionary[str, Question] = WeakValueDictionary()


def visible(text: str) -> str:
    """Show characters that could hide or reorder part of the text."""
    return "".join(
        f"\\u{ord(c):04x}" if unicodedata.category(c) == "Cf" and c not in _JOINERS else c
        for c in text
    )


def view(approval: Approval, arguments: dict, status: str, ident: str | None = None) -> dict:
    shown = {
        "service": visible(approval.service),
        "action": visible(approval.action),
        "details": visible(json.dumps(arguments, ensure_ascii=False, indent=2)),
        "status": status,
    }
    return {"id": ident, **shown} if ident else shown


def open_question(approval: Approval) -> Question:
    question = Question(approval)
    _waiting[question.id] = question
    return question


async def wait(question: Question) -> str:
    """The user's answer: once, always, denied, or expired without one."""
    try:
        return await asyncio.wait_for(question.answer, WAIT_SECONDS)
    except TimeoutError:
        return "expired"
    finally:
        _waiting.pop(question.id, None)


async def answer(ident: str, decision: str) -> bool:
    """Answer an open question once. False when it is not open anymore."""
    question = _waiting.pop(ident, None)
    if question is None or question.answer.done():
        return False
    if decision == "always":
        try:
            await allow(question.approval)
        except Exception:
            if not question.answer.done():
                _waiting[ident] = question
            raise
    if question.answer.done():
        return False
    question.answer.set_result(decision)
    return True


def ident(approval: Approval) -> str:
    return hashlib.sha256(approval.key.encode()).hexdigest()


def _state_key(approval: Approval) -> str:
    return ALWAYS_PREFIX + ident(approval)


async def allow(approval: Approval) -> None:
    """Run this action from now on without asking."""
    values = {
        "value": json.dumps({"service": approval.service, "action": approval.action}),
        "updated_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    statement = insert(AppState).values(key=_state_key(approval), **values)
    async with async_session_factory.begin() as db:
        await db.execute(
            statement.on_conflict_do_update(index_elements=[AppState.key], set_=values)
        )


async def always_allowed(approval: Approval) -> bool:
    try:
        async with async_session_factory() as db:
            return await db.get(AppState, _state_key(approval)) is not None
    except Exception:
        logger.exception("Could not read the allowed actions; asking instead")
        return False


async def list_always() -> list[dict]:
    async with async_session_factory() as db:
        rows = await db.scalars(
            select(AppState)
            .where(AppState.key.startswith(ALWAYS_PREFIX, autoescape=True))
            .order_by(AppState.updated_at, AppState.key)
        )
        return [
            {"id": row.key.removeprefix(ALWAYS_PREFIX), **json.loads(row.value)} for row in rows
        ]


async def forget_always(ident: str) -> bool:
    async with async_session_factory.begin() as db:
        result = await db.execute(delete(AppState).where(AppState.key == ALWAYS_PREFIX + ident))
        return bool(result.rowcount)

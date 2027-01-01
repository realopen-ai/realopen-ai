"""What the tools found for earlier messages of a chat.

A saved reply keeps its tool calls, but the model is only sent its text. Without
them it takes a result for its own knowledge and cannot answer a follow-up.
"""

import json
import uuid

from sqlalchemy import select

from app.agent.base import ToolType
from app.db.models import Message
from app.services.chat.branches import active_message_ids
from app.services.chat.conversations import message_to_dict

REPLIES = 2  # replies with tools that are looked at, newest first
LOOK_BACK = 8  # replies that are read to find them
_HIDDEN = {ToolType.TOOL_ACCESS.value, ToolType.TOOL_OUTPUT.value, ToolType.SKILL.value}


def _used(blocks):
    """The finished tool calls of one reply, without the steps of the app itself."""
    calls = [b.get("tool_call") or {} for b in blocks or [] if b.get("type") == "tool_call"]
    return [
        call
        for call in calls
        if call.get("type") not in _HIDDEN and call.get("status") not in {None, "running"}
    ]


async def for_chat(session, conversation_id, messages) -> list[list[dict]]:
    """Tool calls of the latest replies that used any, newest first.

    Only replies the model is sent count: a reply that is being written again,
    or one of another branch, is not among the messages.
    """
    sent = {
        str(m.get("content") or "").strip() for m in messages if m.get("role") == "assistant"
    } - {""}
    if not conversation_id or not sent:
        return []
    ident = uuid.UUID(str(conversation_id))
    async with session() as db:
        rows = await db.scalars(
            select(Message)
            .where(
                Message.conversation_id == ident,
                Message.id.in_(active_message_ids(ident)),
                Message.role == "assistant",
            )
            .order_by(Message.created_at.desc())
            .limit(LOOK_BACK)
        )
        replies = [await message_to_dict(row) for row in rows]
    found = [_used(r["blocks"]) for r in replies if (r["content"] or "").strip() in sent]
    return [calls for calls in found if calls][:REPLIES]


def _asked(call) -> str:
    """What the tool was asked, as far as the saved call tells."""
    details = (call.get("approval") or {}).get("details")
    try:
        details = json.dumps(json.loads(details), ensure_ascii=False)
    except (TypeError, ValueError):
        pass
    return str(call.get("query") or details or "")[:300]


def describe(replies, limit: int) -> str:
    """The calls with their results, in at most about ``limit`` characters.

    The newest reply gets most of the room. What one short result leaves is
    given to the others.
    """
    parts = []
    for index, calls in enumerate(replies):
        room = limit * 3 // 4 if index == 0 else limit // 4
        calls = calls[-6:]
        texts = [str(c.get("output") or c.get("error") or "").strip() for c in calls]
        shares = {}
        for done, i in enumerate(sorted(range(len(texts)), key=lambda i: len(texts[i]))):
            shares[i] = min(len(texts[i]), room // (len(texts) - done))
            room -= shares[i]
        lines = []
        for i, (call, text) in enumerate(zip(calls, texts)):
            service = (call.get("approval") or {}).get("service")
            name = f"{service}: {call.get('title')}" if service else call.get("title")
            asked = _asked(call)
            lines.append(
                f"- {name or call.get('type')} ({call['status']})"
                + (f", asked: {asked}" if asked else "")
            )
            if text:
                cut = shares[i] < len(text)
                lines.append(
                    f"  Result: {text[: shares[i]]}"
                    + (f" [… {len(text) - shares[i]} more characters not shown]" if cut else "")
                )
        when = "For the previous message" if index == 0 else "Before that"
        parts.append(f"{when}:\n" + "\n".join(lines))
    return "\n\n".join(parts)

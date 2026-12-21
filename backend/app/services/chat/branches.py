"""Active transcript paths and non-destructive user-message edits."""

import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select, update, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Message
from app.services.chat.streams import get_stream


def ancestor_ids(conversation_id, leaf_id):
    path = (
        select(Message.id, Message.parent_message_id)
        .where(Message.conversation_id == conversation_id, Message.id == leaf_id)
        .cte(recursive=True)
    )
    path = path.union_all(
        select(Message.id, Message.parent_message_id)
        .join(path, Message.id == path.c.parent_message_id)
        .where(Message.conversation_id == conversation_id)
    )
    return select(path.c.id)


def active_message_ids(conversation_id):
    leaf = (
        select(Conversation.active_leaf_message_id)
        .where(Conversation.id == conversation_id)
        .scalar_subquery()
    )
    return ancestor_ids(conversation_id, leaf)


def ensure_idle(conversation_id):
    stream = get_stream(str(conversation_id))
    if stream and not stream.done:
        raise HTTPException(409, "Wait for the current response to finish")


async def lock_conversation(db, conversation_id):
    conversation = await db.scalar(
        select(Conversation).where(Conversation.id == conversation_id).with_for_update()
    )
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    ensure_idle(conversation_id)
    return conversation


def reset_context(conversation):
    conversation.summary = None
    conversation.summary_embedding = None
    conversation.summary_at = None
    conversation.memory_watermark_message_id = None
    conversation.updated_at = datetime.utcnow()


async def edit_user_message(
    db: AsyncSession, conversation_id: uuid.UUID, message_id: uuid.UUID, content: str
):
    conversation = await lock_conversation(db, conversation_id)
    source = await db.scalar(
        select(Message).where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.id.in_(active_message_ids(conversation_id)),
        )
    )
    if source is None:
        raise HTTPException(404, "Active user message not found")
    if not content.strip():
        raise HTTPException(400, "A message cannot be empty")
    if content == source.content:
        raise HTTPException(409, "The message has not changed")
    ident = uuid.uuid4()
    message = Message(
        id=ident,
        conversation_id=conversation_id,
        parent_message_id=source.parent_message_id,
        branch_leaf_message_id=ident,
        role="user",
        content=content,
        model=source.model,
        blocks=source.blocks,
        has_image=source.has_image,
        has_document=source.has_document,
        image_count=source.image_count,
        document_count=source.document_count,
        attachment_source_message_id=source.attachment_source_message_id or source.id,
        completion_status="completed",
    )
    db.add(message)
    await db.flush()
    conversation.active_leaf_message_id = ident
    reset_context(conversation)
    # Ancestor user turns remember this nested branch when navigating away.
    await db.execute(
        update(Message)
        .where(
            Message.id.in_(ancestor_ids(conversation_id, ident)),
            Message.role == "user",
        )
        .values(branch_leaf_message_id=ident)
    )
    await db.flush()
    return message


async def select_user_branch(db, conversation_id, message_id, target_id):
    conversation = await lock_conversation(db, conversation_id)
    source = await db.scalar(
        select(Message).where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.id.in_(active_message_ids(conversation_id)),
        )
    )
    if source is None:
        raise HTTPException(404, "Active user message not found")
    target = await db.scalar(
        select(Message).where(
            Message.id == target_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.parent_message_id == source.parent_message_id,
        )
    )
    if target is None:
        raise HTTPException(404, "Prompt version not found")
    leaf_id = target.branch_leaf_message_id or target.id
    # Update only the chosen branch's ancestors; sibling tips stay intact.
    conversation.active_leaf_message_id = leaf_id
    reset_context(conversation)
    await db.execute(
        update(Message)
        .where(
            Message.id.in_(ancestor_ids(conversation_id, target.id)),
            Message.role == "user",
        )
        .values(branch_leaf_message_id=leaf_id)
    )
    await db.flush()


async def prompt_versions(db, conversation_id, messages):
    users = [m for m in messages if m.role == "user" and hasattr(m, "parent_message_id")]
    if not users:
        return {}
    parents = {m.parent_message_id for m in users}
    rows = (
        (
            await db.execute(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.role == "user",
                    or_(
                        Message.parent_message_id.in_([p for p in parents if p is not None]),
                        Message.parent_message_id.is_(None) if None in parents else False,
                    ),
                )
                .order_by(Message.created_at, Message.id)
            )
        )
        .scalars()
        .all()
    )
    groups = {}
    for row in rows:
        groups.setdefault(row.parent_message_id, []).append(
            {"id": str(row.id), "content": row.content}
        )
    return {str(m.id): groups.get(m.parent_message_id, []) for m in users}

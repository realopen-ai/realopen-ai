"""
Conversation persistence service.

Handles CRUD operations for conversations and messages using
SQLAlchemy async sessions.
"""

import logging
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from app.core.times import epoch_ms
from app.db.models import Conversation, Message, Document, Memory
from app.services.chat.streams import get_stream

logger = logging.getLogger(__name__)

# Default title applied to freshly created conversations. The auto-titling
# service (services/chat/titles.py) replaces it with a short LLM-
# generated title after the first user message.
DEFAULT_TITLE = "New Chat"


async def create_conversation(
    db: AsyncSession,
    title: str = DEFAULT_TITLE,
    model: Optional[str] = None,
    project_id: uuid.UUID | None = None,
) -> Conversation:
    """Create a new conversation."""
    conv = Conversation(
        id=uuid.uuid4(),
        title=title,
        model=model,
        project_id=project_id,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(conv)
    await db.flush()
    return conv


async def get_conversation(db: AsyncSession, conversation_id: uuid.UUID) -> Optional[Conversation]:
    """Get a conversation by ID."""
    result = await db.execute(select(Conversation).where(Conversation.id == conversation_id))
    return result.scalar_one_or_none()


async def list_conversations(
    db: AsyncSession,
    limit: int = 50,
    offset: int = 0,
    archived: Optional[bool] = None,
    query: str = "",
) -> List[Conversation]:
    """List conversations.

    Ordering: pinned conversations first (most recently pinned at the top),
    then everything else by most recently updated.

    ``archived`` filters the result:
      * ``None``  — all conversations (pinned-first ordering still applies)
      * ``False`` — only active conversations (sidebar main list)
      * ``True``  — only archived conversations (sidebar "Archived" section)

    ``query`` keeps the conversations whose title contains it.
    """
    stmt = select(Conversation).where(Conversation.is_notebook.is_(False))
    if query.strip():
        stmt = stmt.where(Conversation.title.icontains(query.strip(), autoescape=True))
    if archived is not None:
        stmt = stmt.where(Conversation.archived.is_(archived))
    stmt = stmt.order_by(
        Conversation.pinned.desc(),
        Conversation.pinned_at.desc(),
        Conversation.updated_at.desc(),
    )
    result = await db.execute(stmt.limit(limit).offset(offset))
    return list(result.scalars().all())


async def update_conversation_title(
    db: AsyncSession, conversation_id: uuid.UUID, title: str
) -> None:
    """Update a conversation's title."""
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(title=title, updated_at=datetime.utcnow())
    )
    await db.flush()


async def set_conversation_flags(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    pinned: Optional[bool] = None,
    archived: Optional[bool] = None,
) -> bool:
    """Set a conversation's pinned / archived flags.

    Only flags explicitly passed as ``True`` / ``False`` are changed
    (``None`` = leave unchanged). Returns ``True`` if the conversation
    exists, ``False`` if it was not found.

    Pinning an archived conversation also unarchives it — a pinned chat
    would otherwise be invisible in the main sidebar list.
    """
    conv = await get_conversation(db, conversation_id)
    if not conv:
        return False

    now = datetime.utcnow()
    values: dict = {}

    if pinned is not None:
        values["pinned"] = pinned
        values["pinned_at"] = now if pinned else None
        # A pinned chat must be visible: pin implies unarchive.
        if pinned and conv.archived:
            values["archived"] = False
            values["archived_at"] = None

    if archived is not None:
        # Don't clobber the unarchive triggered by pinning above.
        if "archived" not in values:
            values["archived"] = archived
            values["archived_at"] = now if archived else None
        # Archiving unpins — an archived chat can't float on top of the
        # main list it no longer appears in.
        if archived and conv.pinned:
            values["pinned"] = False
            values["pinned_at"] = None

    if values:
        await db.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(**values)
        )
        await db.flush()
    return True


async def delete_conversation(db: AsyncSession, conversation_id: uuid.UUID) -> None:
    """Delete a conversation and all its messages. What it taught is kept."""
    conversation = await db.get(Conversation, conversation_id)
    if conversation and conversation.is_notebook is True:
        raise HTTPException(409, "Delete the notebook instead of its conversation")
    await db.execute(delete(Message).where(Message.conversation_id == conversation_id))
    # The database refuses to delete a chat that memories still point to. They
    # keep their date: nothing about them has changed.
    await db.execute(
        update(Memory)
        .where(Memory.conversation_id == conversation_id)
        .values(conversation_id=None, updated_at=Memory.updated_at)
        .execution_options(synchronize_session=False)
    )
    await db.execute(delete(Conversation).where(Conversation.id == conversation_id))
    await db.flush()


async def add_message(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    role: str,
    content: str,
    model: Optional[str] = None,
    tokens: Optional[int] = None,
    has_image: bool = False,
    has_document: bool = False,
    image_count: int = 0,
    document_count: int = 0,
    blocks: Optional[list] = None,
    generation_duration: Optional[float] = None,
    deliverables: Optional[list] = None,
    modality: Optional[str] = None,
    completion_status: str = "completed",
    response_versions: Optional[list] = None,
    response_version_index: Optional[int] = None,
) -> Message:
    """Add a message to a conversation.

    For assistant messages, `blocks` is the ordered array of rendering
    blocks (thinking / text / tool_call / error) and `content` is the
    concatenation of text blocks (for tsvector search). For user messages,
    `blocks` may store the command source selection and `content` is the user's text.

    `deliverables` is an optional array of file metadata for generated
    deliverables (reports, etc.) — persisted so the frontend can render
    download badges that survive page refresh.

    `modality` marks the input/output source of the message — "text"
    (default, NULL) or "voice". It is metadata only: voice messages are
    normal messages everywhere else. See migration c4e8f2a1b6d3.
    """
    parent_id = await db.scalar(
        select(Conversation.active_leaf_message_id)
        .where(Conversation.id == conversation_id)
        .with_for_update()
    )
    msg = Message(
        id=uuid.uuid4(),
        parent_message_id=parent_id,
        conversation_id=conversation_id,
        role=role,
        content=content,
        model=model,
        tokens=tokens,
        has_image=has_image,
        has_document=has_document,
        image_count=image_count,
        document_count=document_count,
        blocks=blocks,
        generation_duration=generation_duration,
        deliverables=deliverables,
        modality=modality,
        completion_status=completion_status,
        response_versions=response_versions,
        response_version_index=response_version_index,
        created_at=datetime.utcnow(),
    )
    db.add(msg)
    await db.flush()
    # Every persistence path (text, voice, temporary-chat saving) appends to
    # the selected branch through this shared service.
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(updated_at=datetime.utcnow(), active_leaf_message_id=msg.id)
    )
    from app.services.chat.branches import ancestor_ids

    await db.execute(
        update(Message)
        .where(
            Message.id.in_(ancestor_ids(conversation_id, msg.id)),
            Message.role == "user",
        )
        .values(branch_leaf_message_id=msg.id)
    )
    return msg


async def get_messages(
    db: AsyncSession, conversation_id: uuid.UUID, limit: Optional[int] = None
) -> List[Message]:
    """Get messages for a conversation, oldest first.

    ``limit`` keeps the latest ones: a long conversation must not lose its end.
    """
    from app.services.chat.branches import active_message_ids

    result = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.id.in_(active_message_ids(conversation_id)),
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    messages = list(result.scalars().all())[::-1]
    stream = get_stream(str(conversation_id))
    changed = False
    if stream is None or stream.done:
        for message in messages:
            # Text streams survive browser disconnects, but not backend restarts.
            # Voice has a separate session owner and is not reconciled here.
            if (
                getattr(message, "completion_status", None) == "streaming"
                and getattr(message, "modality", None) != "voice"
            ):
                message.completion_status = "error"
                changed = True
    if changed:
        await db.flush()
    return messages


async def persist_message_standalone(
    conv_id: uuid.UUID,
    role: str,
    content: str,
    model: Optional[str] = None,
    **kwargs,
) -> Optional[uuid.UUID]:
    """Persist a message using an independent DB session with explicit commit.

    This is safe to call from inside a StreamingResponse generator or a
    WebSocket session task because it creates its own session — it does not
    depend on any request-scoped get_db() session.

    Shared by the text-chat streaming endpoints (previously the private
    ``_persist_message`` in app/api/chat.py) and the voice WebSocket session
    (app/voice/session.py).

    Returns the new message's ID on success, or None on failure.
    """
    from app.db.session import async_session_factory

    try:
        async with async_session_factory() as session:
            msg = await add_message(session, conv_id, role, content, model=model, **kwargs)
            await session.commit()
        logger.debug(
            "%s message committed to DB (conv_id=%s, content_len=%d, msg_id=%s)",
            role,
            conv_id,
            len(content),
            msg.id,
        )
        return msg.id
    except Exception as e:
        logger.error("Failed to persist %s message: %s", role, e)
        return None


async def update_message_standalone(
    message_id: uuid.UUID,
    *,
    content: str,
    blocks: Optional[list] = None,
    generation_duration: Optional[float] = None,
    deliverables: Optional[list] = None,
    completion_status: str = "streaming",
    model: Optional[str] = None,
) -> bool:
    """Update a streamed assistant message using an independent session."""
    from app.db.session import async_session_factory

    try:
        async with async_session_factory() as session:
            result = await session.execute(
                update(Message)
                .where(Message.id == message_id)
                .values(
                    **({"model": model} if model is not None else {}),
                    content=content,
                    blocks=blocks,
                    generation_duration=generation_duration,
                    deliverables=deliverables,
                    completion_status=completion_status,
                )
            )
            await session.commit()
        if result.rowcount != 1:
            logger.warning("Streamed message %s was not found for update", message_id)
            return False
        return True
    except Exception as e:
        logger.error("Failed to update streamed message %s: %s", message_id, e)
        return False


async def save_document(
    db: AsyncSession,
    filename: str,
    content: str,
    message_id: Optional[uuid.UUID] = None,
) -> Document:
    """Save an uploaded document."""
    doc = Document(
        id=uuid.uuid4(),
        filename=filename,
        content=content,
        message_id=message_id,
        created_at=datetime.utcnow(),
    )
    db.add(doc)
    await db.flush()
    return doc


async def conversation_to_dict(conv: Conversation) -> dict:
    """Convert a Conversation ORM object to a dict for API responses.

    Exposes the cross-session summary fields (summary, summary_at) so the
    frontend can display what was injected as past-conversation context.
    """
    return {
        "id": str(conv.id),
        "isNotebook": bool(getattr(conv, "is_notebook", False)),
        "projectId": str(conv.project_id) if getattr(conv, "project_id", None) else None,
        "title": conv.title,
        "model": conv.model,
        "sandboxId": str(conv.sandbox_id) if conv.sandbox_id else None,
        "createdAt": epoch_ms(conv.created_at),
        "updatedAt": epoch_ms(conv.updated_at),
        # Sidebar organization flags (three-dots menu)
        "pinned": bool(conv.pinned),
        "archived": bool(conv.archived),
        "pinnedAt": epoch_ms(conv.pinned_at) if getattr(conv, "pinned_at", None) else None,
        "archivedAt": epoch_ms(conv.archived_at) if getattr(conv, "archived_at", None) else None,
        # Cross-session context visibility — lets the Brain page show
        # which conversations have been summarized and what the summary is.
        "summary": conv.summary if hasattr(conv, "summary") else None,
        "summaryAt": (
            epoch_ms(conv.summary_at)
            if hasattr(conv, "summary_at") and conv.summary_at
            else None
        ),
    }


async def message_to_dict(msg: Message) -> dict:
    """Convert a Message ORM object to a dict for API responses."""
    result = {
        "id": str(msg.id),
        "conversationId": str(msg.conversation_id),
        "role": msg.role,
        "content": msg.content,
        "model": msg.model,
        "tokens": msg.tokens,
        "hasImage": msg.has_image,
        "hasDocument": msg.has_document,
        "imageCount": msg.image_count,
        "documentCount": msg.document_count,
        "createdAt": epoch_ms(msg.created_at),
    }

    # User command selections share the JSONB column with assistant blocks.
    # The frontend renders assistant blocks in order
    # to preserve the chronological flow of multi-round agent turns.
    if msg.role == "user":
        result["blocks"] = None
        for block in msg.blocks or []:
            if block.get("type") == "selected_sources":
                result["selectedSourceIds"] = block["ids"]
                result["selectedSourceTitles"] = block.get("titles", {})
                if block.get("pinned_artifact"):
                    result["pinnedArtifact"] = block["pinned_artifact"]
                break
    elif msg.blocks is not None:
        result["blocks"] = msg.blocks
    else:
        result["blocks"] = None

    if msg.generation_duration is not None:
        result["generationDuration"] = msg.generation_duration

    # deliverables — array of file metadata for generated reports etc.
    # NULL when no deliverables were produced. The frontend renders
    # download badges from this so they survive page refresh.
    if msg.deliverables is not None:
        result["deliverables"] = msg.deliverables
    else:
        result["deliverables"] = None

    # modality — "voice" for messages captured/spoken through the voice
    # pipeline, NULL (omitted) for regular text messages.
    if getattr(msg, "modality", None):
        result["modality"] = msg.modality

    result["completionStatus"] = getattr(msg, "completion_status", "completed")

    versions = getattr(msg, "response_versions", None)
    if isinstance(versions, list) and versions:
        latest = dict(result)
        versions = [*versions, latest]
        index = getattr(msg, "response_version_index", None)
        if not isinstance(index, int) or not 0 <= index < len(versions):
            index = len(versions) - 1
        result = {
            **versions[index],
            "id": str(msg.id),
            "conversationId": str(msg.conversation_id),
            "role": msg.role,
        }
        result["responseVersions"] = versions
        result["responseVersionIndex"] = index
    return result


async def prepare_regeneration(
    db: AsyncSession, conversation_id: uuid.UUID, message_id: uuid.UUID,
) -> tuple[list[dict[str, str]], uuid.UUID]:
    """Archive the current response without inserting another user turn."""
    message = await db.scalar(
        select(Message)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
        )
        .with_for_update()
    )
    if message is None:
        raise HTTPException(404, "Assistant message not found")
    if message.completion_status == "streaming":
        raise HTTPException(409, "Wait for the current response to finish")
    # Regeneration keeps later turns intact. The model context stops at this
    # response's preceding user turn; it never sees the response being replaced.
    history = await get_messages(db, conversation_id)
    index = next((i for i, item in enumerate(history) if item.id == message.id), None)
    if index is None or index == 0 or history[index - 1].role != "user":
        raise HTTPException(409, "The response has no preceding user message")
    context = [await message_to_dict(item) for item in history[:index]]
    snapshot = await message_to_dict(message)
    versions = snapshot.pop("responseVersions", None)
    snapshot.pop("responseVersionIndex", None)
    # The last version is the latest stored response, even when viewing an older one.
    message.response_versions = versions if versions else [snapshot]
    message.response_version_index = None
    message.completion_status = "streaming"
    message.content = ""
    message.blocks = []
    message.deliverables = None
    message.generation_duration = None
    await db.flush()
    source_user_id = history[index - 1].id
    return [{"role": item["role"], "content": item["content"]} for item in context], source_user_id

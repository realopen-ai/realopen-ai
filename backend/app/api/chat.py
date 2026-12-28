"""
Chat API endpoints.

Supports:
- Plain text chat (streaming & non-streaming)
- Image input (auto-invokes vision model)
- Document upload (digested synchronously into the RAG knowledge base)
- AI agent with tool calling (web search, vision, code exec, rag_search)
- Conversation persistence via PostgreSQL
"""

import base64
import asyncio
import json
import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, List, Literal, Optional
import uuid

import httpx
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, Json
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified
from app.db.models import Conversation, Document, Message, Project

from app.core.prompt_security import untrusted_context_message
from app.services.chat import projects as project_service
from app.agent.service import run_agent_stream
from app.agent.routing import is_find_command, is_sources_command
from app.agent.coder.resume import resume_coder_stream
from app.services.sandbox.coder_tasks import resumable_task
from app.config import settings
from app.core.logger import get_debug_logger, RequestTimer, is_debug
from app.db.session import get_db, async_session_factory
from app.services.chat import conversations as conv_service
from app.services.chat import temporary as temporary_chats
from app.services.chat.command_sources import (
    MAX_SELECTION,
    PinnedArtifact,
    list_sources,
    saved_selection_blocks,
    selection_blocks,
)
from app.services.documents.file_check import UnreadableFile, check_image
from app.services.safe_paths import confined_path
from app.services.documents.previews import render_document_thumbnail
from app.services.inference import model_prefs
from app.services.lens.attachments import save_images
from app.services.inference import providers
from app.services.retrieval import rag as rag_service
from app.services.chat.blocks import BlockBuilder as _BlockBuilder
from app.services.chat import branches as chat_branches
from app.services.chat.temporary_branches import GRAPH_FIELDS, validate_import_graph
from app.services.chat.conversations import persist_message_standalone
from app.services.chat.conversations import update_message_standalone
from app.services.chat.conversations import DEFAULT_TITLE
from app.services.memory.extractor import maybe_run_memory_extraction
from app.services.chat.titles import maybe_generate_and_save_title
from app.services.chat.streams import get_stream, start_stream, stop_stream, with_heartbeats
from app.services.memory.conversation import maybe_summarize_conversation
from app.services.agent_runtime.activity import activity_events
from app.services.memory.background import (
    mark_stream_active,
    mark_stream_idle,
)
from app.core import metrics as app_metrics

logger = logging.getLogger(__name__)
dbg = get_debug_logger(__name__)

router = APIRouter()


async def _stream_conversation_summary(conversation_id, model):
    async def summarize(on_start):
        async with async_session_factory() as db:
            summarized = await maybe_summarize_conversation(
                db, conversation_id, model, on_start=on_start
            )
            if summarized:
                await db.commit()
                _log("   📝 conversation summarized for cross-session memory")
            return summarized

    async for activity in activity_events(summarize, "conversation_summary"):
        if activity.get("event"):
            yield "data: " + json.dumps(activity) + "\n\n"


def _log(msg: str, *args: Any) -> None:
    """Print + log a debug message. Uses print() for guaranteed visibility."""
    if is_debug():
        try:
            formatted = msg % args if args else msg
        except (TypeError, ValueError):
            formatted = f"{msg} {args}"
        print(f"[chat] {formatted}", flush=True)
        logger.debug(msg, *args)


# ─── Request / Response Models ───────────────────────────────────────


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    model: Optional[str] = None
    stream: bool = False
    conversation_id: Optional[str] = None
    # Slash command options from frontend
    model_override: Optional[str] = None
    shrug: Optional[bool] = None
    reuse_user_message_id: uuid.UUID | str | None = None
    regenerate_message_id: uuid.UUID | str | None = None
    user_message_id: str | None = Field(default=None, max_length=128)
    attachment_source_message_id: str | None = Field(default=None, max_length=128)
    active_message_ids: list[str] | None = Field(default=None, max_length=2000)
    resume_coder_task_id: Optional[uuid.UUID] = None
    temporary_id: Optional[uuid.UUID] = None
    selected_source_ids: list[uuid.UUID] = Field(
        default_factory=list, max_length=MAX_SELECTION
    )
    pinned_artifact: PinnedArtifact | None = None


class ChatResponse(BaseModel):
    model: str
    message: ChatMessage
    done: bool
    total_duration: Optional[int] = None
    eval_count: Optional[int] = None
    conversation_id: Optional[str] = None


class ConversationListResponse(BaseModel):
    conversations: List[dict]


class ConversationDetailResponse(BaseModel):
    conversation: dict
    messages: List[dict]


# ─── Endpoints ───────────────────────────────────────────────────────


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """Send a chat completion request to Ollama (non-streaming).

    The `model` field accepts:
    - A role name: "default", "default_vision", "default_coder"
    - A type name: "chat", "vision", "embedding" (resolved to default_<type>)
    - A direct Ollama model ID: "qwen3:4b"
    """
    dbg(
        "🔵 POST /chat  model=%s  model_override=%s  stream=%s  conv_id=%s  messages_count=%d",
        request.model,
        request.model_override,
        request.stream,
        request.conversation_id,
        len(request.messages),
    )

    with RequestTimer("chat_endpoint", logger):
        raw_model = request.model_override or request.model or "default"
        resolved_model = await model_prefs.resolve_chat_request_model(raw_model)
        dbg("   resolved_model=%s (raw=%s)", resolved_model, raw_model)

        # Persist conversation if ID provided
        conv_id = None
        if request.conversation_id:
            try:
                conv_id = _parse_uuid(request.conversation_id)
                dbg("   parsed conversation_id=%s", conv_id)
            except ValueError:
                dbg("   ⚠️  invalid conversation_id=%s", request.conversation_id)

        if conv_id:
            user_content = request.messages[-1].content if request.messages else ""
            await conv_service.add_message(db, conv_id, "user", user_content)
            # The title service uses its own short-lived session, and the user
            # turn must also survive a disconnect during model inference.
            await db.commit()
            dbg("   ✅  saved user message to DB (conv_id=%s)", conv_id)

            # Title the durable conversation before starting model inference.
            # A failure remains non-fatal and never blocks the assistant call.
            try:
                new_title = await maybe_generate_and_save_title(conv_id, user_content)
                if new_title:
                    dbg("   🏷️  conversation auto-titled: %r", new_title)
            except Exception as e:
                dbg("   ⚠️  auto-title failed (non-fatal): %s", e)

        try:
            dbg(
                "   ➡️  sending chat request (provider=%s)  model=%s",
                providers.provider_of(resolved_model),
                resolved_model,
            )
            # Provider-routed call;
            # always returns an Ollama-shaped response dict.
            messages = [{"role": m.role, "content": m.content} for m in request.messages]
            project = await project_service.project_for_conversation(db, conv_id)
            if project is not None:
                instructions = project_service.shared_instructions(project)
                if instructions:
                    messages.insert(0, {"role": "system", "content": instructions.strip()})
                documents = await project_service.project_documents(db, project.id)
                if user_content.strip() and documents:
                    sources = await rag_service.search_documents(
                        db,
                        query=user_content,
                        conversation_id=conv_id,
                        document_ids=[doc.id for doc in documents],
                    )
                    if sources:
                        messages.insert(
                            -1,
                            untrusted_context_message(
                                "project document excerpts",
                                rag_service.format_sources_for_llm(sources),
                            ),
                        )
            data = await providers.chat_once(
                resolved_model,
                messages,
                timeout=1200.0,
            )
            dbg(
                "   ⬅️  LLM responded  total_duration=%s  eval_count=%s",
                data.get("total_duration"),
                data.get("eval_count"),
            )

            # Save assistant message
            if conv_id:
                content = data.get("message", {}).get("content", "")
                await conv_service.add_message(
                    db, conv_id, "assistant", content, model=resolved_model
                )
                dbg("   saved assistant message to DB (conv_id=%s)", conv_id)

            return ChatResponse(
                model=resolved_model,
                message=ChatMessage(
                    **data.get("message", {"role": "assistant", "content": ""})
                ),
                done=True,
                total_duration=data.get("total_duration"),
                eval_count=data.get("eval_count"),
                conversation_id=str(conv_id) if conv_id else None,
            )
        except httpx.ConnectError:
            logger.error("Cannot connect to the model provider for %s", resolved_model)
            dbg("   ❌ ConnectError for model %s", resolved_model)
            return ChatResponse(
                model=resolved_model,
                message=ChatMessage(
                    role="assistant",
                    content=(
                        "Error: Cannot connect to AI engine. Please ensure Ollama "
                        "is running (or the cloud provider is reachable)."
                    ),
                ),
                done=True,
            )
        except httpx.HTTPStatusError as e:
            logger.error("LLM provider error: %s", e)
            dbg("   ❌ HTTPStatusError from provider: %s", e)
            return ChatResponse(
                model=resolved_model,
                message=ChatMessage(
                    role="assistant",
                    content=f"Error from AI engine: {e.response.status_code}",
                ),
                done=True,
            )


async def _persist_message(
    conv_id: uuid.UUID, role: str, content: str, model: str | None = None, **kwargs
) -> uuid.UUID | None:
    """Persist a message using an independent DB session with explicit commit.

    Thin alias over the shared ``persist_message_standalone`` in
    app/services/chat/conversations.py (moved here so the voice WebSocket
    session can reuse the exact same persistence path). Behavior is
    identical to the previous inline implementation.

    Returns the new message's ID on success, or None on failure.
    """
    msg_id = await persist_message_standalone(conv_id, role, content, model, **kwargs)
    if msg_id is not None:
        _log(
            "   ✅ %s message committed to DB (conv_id=%s, content_len=%d, msg_id=%s)",
            role,
            conv_id,
            len(content),
            msg_id,
        )
    else:
        _log("  ❌ Failed to persist %s message", role)
    return msg_id


async def _persist_assistant_snapshot(
    conv_id: uuid.UUID,
    model: str,
    builder: _BlockBuilder,
    message_id: uuid.UUID | None,
    completion_status: str,
) -> uuid.UUID | None:
    """Create or update the single durable assistant row for a live turn."""
    builder.finish_open_thinking()
    values = {
        "content": builder.get_text_content(),
        "blocks": builder.to_db_blocks(),
        "generation_duration": builder.generation_duration,
        "deliverables": builder.deliverables if builder.deliverables else None,
        "completion_status": completion_status,
    }
    if message_id is None:
        return await _persist_message(
            conv_id,
            "assistant",
            values.pop("content"),
            model=model,
            **values,
        )
    await update_message_standalone(message_id, model=model, **values)
    return message_id


# ─── Memory extraction helper ──────────────────────────────────────────
#
# The implementation moved to app/services/memory/extractor.py (public
# function ``maybe_run_memory_extraction``) so the voice WebSocket session
# shares the exact same post-turn behavior. The private alias below keeps
# every internal reference in this module unchanged.


async def _maybe_run_memory_extraction(
    conv_id: uuid.UUID,
    full_assistant_content: str,
    request_messages: list,
) -> tuple[int, bool, bool]:
    """Check the conversation watermark and enqueue memory extraction if due.

    Thin alias over the shared ``maybe_run_memory_extraction`` in
    app/services/memory/extractor.py — same behavior, same return shape
    (added_count, did_run, pending).
    """
    return await maybe_run_memory_extraction(
        conv_id, full_assistant_content, request_messages
    )


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    return await _chat_stream(request)


@router.post("/chat/temporary/stream")
async def temporary_chat_stream(request: ChatRequest):
    """Stream a text turn without creating a conversation or saving messages."""
    if request.pinned_artifact:
        raise HTTPException(422, "Pinned artifact previews require a saved chat")
    if request.conversation_id or request.resume_coder_task_id:
        raise HTTPException(
            400, "Temporary chat cannot use a saved conversation or task"
        )
    if request.temporary_id is None:
        raise HTTPException(422, "Temporary chat ID is required")
    session = temporary_chats.get_session(request.temporary_id)
    return await _chat_stream(request, temporary=True, session=session)


@router.post("/chat/temporary/stream/multipart")
async def temporary_chat_with_files(
    temporary_id: uuid.UUID = Form(...),
    messages: str = Form(...),
    model: str | None = Form(None),
    model_override: str | None = Form(None),
    images: list[UploadFile] = File(default=[]),
    documents: list[UploadFile] = File(default=[]),
    selected_source_ids: list[uuid.UUID] = Form(default=[], max_length=MAX_SELECTION),
    user_message_id: str | None = Form(None, max_length=128),
    active_message_ids: list[str] | None = Form(None),
):
    try:
        request = ChatRequest(
            messages=json.loads(messages),
            user_message_id=user_message_id,
            active_message_ids=active_message_ids,
            model=model,
            model_override=model_override,
            selected_source_ids=selected_source_ids,
        )
    except ValueError:
        raise HTTPException(422, "Invalid chat messages") from None
    if not request.messages or request.messages[-1].role != "user":
        raise HTTPException(422, "Attachments require a user message")
    session = temporary_chats.get_session(temporary_id)
    return await _chat_stream(
        request,
        temporary=True,
        session=session,
        files=[
            *((file, True) for file in images),
            *((file, False) for file in documents),
        ],
    )


async def _chat_stream(
    request: ChatRequest,
    *,
    temporary: bool = False,
    session: temporary_chats.TemporaryChat | None = None,
    files=(),
):
    _log(
        "🔵 POST /chat/stream  model=%s  model_override=%s  stream=%s  "
        "conv_id=%s  messages_count=%d",
        request.model,
        request.model_override,
        request.stream,
        request.conversation_id,
        len(request.messages),
    )
    if not temporary:
        _log(
            "   messages=%s",
            [{"role": m.role, "content": m.content[:100]} for m in request.messages],
        )

    messages = [{"role": m.role, "content": m.content} for m in request.messages]

    raw_model = request.model_override or request.model or "default"
    _log("   raw_model=%s", raw_model)
    resolved_model = await model_prefs.resolve_chat_request_model(raw_model)
    _log("   resolved_model=%s", resolved_model)

    # Resolve conversation ID for persistence
    conv_id = None
    if request.conversation_id:
        try:
            conv_id = _parse_uuid(request.conversation_id)
            _log("   parsed conversation_id=%s", conv_id)
        except ValueError:
            _log("   ⚠️  invalid conversation_id=%s", request.conversation_id)

    if request.resume_coder_task_id:
        if not conv_id:
            raise HTTPException(400, "A conversation is required to resume coding.")
        current_stream = get_stream(str(conv_id))
        if current_stream and not current_stream.done:
            raise HTTPException(
                409, "Wait for the current response to finish before resuming."
            )
        async with async_session_factory() as db:
            try:
                await resumable_task(db, request.resume_coder_task_id, conv_id)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None
        resolved_model = await model_prefs.resolve_task_model("coder")

    if not temporary:
        try:
            if request.regenerate_message_id is not None:
                request.regenerate_message_id = _parse_uuid(str(request.regenerate_message_id))
            if request.reuse_user_message_id is not None:
                request.reuse_user_message_id = _parse_uuid(str(request.reuse_user_message_id))
        except ValueError:
            raise HTTPException(422, "Saved messages require UUIDs") from None
    elif (request.reuse_user_message_id or request.regenerate_message_id) and (
        not messages or messages[-1]["role"] != "user"
    ):
        raise HTTPException(422, "A reply requires a user message")
    regeneration_images = []
    if request.reuse_user_message_id and (
        request.regenerate_message_id or request.resume_coder_task_id
    ):
        raise HTTPException(400, "This message cannot be resumed in the requested mode")
    if request.regenerate_message_id or request.reuse_user_message_id:
        if request.resume_coder_task_id:
            raise HTTPException(400, "Regeneration cannot resume a coding task")
        if not conv_id and not temporary:
            raise HTTPException(400, "A conversation is required to regenerate")
        if conv_id:
            current_stream = get_stream(str(conv_id))
            if current_stream and not current_stream.done:
                raise HTTPException(409, "Wait for the current response to finish")
            async with async_session_factory() as db:
                if request.regenerate_message_id:
                    messages, source_user_id = await conv_service.prepare_regeneration(
                        db, conv_id, request.regenerate_message_id
                    )
                else:
                    conversation = await chat_branches.lock_conversation(db, conv_id)
                    if conversation.active_leaf_message_id != request.reuse_user_message_id:
                        raise HTTPException(409, "The selected conversation branch has changed")
                    history = await conv_service.get_messages(db, conv_id)
                    if not history or history[-1].role != "user":
                        raise HTTPException(409, "The selected branch already has a response")
                    messages = [
                        {
                            "role": m.role,
                            "content": (await conv_service.message_to_dict(m))["content"],
                        }
                        for m in history
                    ]
                    source_user_id = request.reuse_user_message_id
                source_user = await db.get(Message, source_user_id)
                if source_user is not None:
                    source_user_id = source_user.attachment_source_message_id or source_user_id
                image_documents = (
                    (
                        await db.execute(
                            select(Document)
                            .where(
                                Document.conversation_id == conv_id,
                                Document.message_id == source_user_id,
                                Document.mime_type.startswith("image/"),
                            )
                            .order_by(Document.created_at, Document.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for document in image_documents:
                    path = confined_path(
                        rag_service.get_document_dir(document.id), Path(document.file_path).name
                    )
                    if not path.is_file():
                        raise HTTPException(
                            409, "The original image attachment is no longer available"
                        )
                    regeneration_images.append(
                        base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode("ascii")
                    )
                await db.commit()

    # Persist the user message EAGERLY using an independent session.
    # We must commit before returning the StreamingResponse because there
    # is no request-scoped DB session to rely on.
    if (
        conv_id
        and messages
        and not (request.regenerate_message_id or request.reuse_user_message_id)
    ):
        await _persist_message(
            conv_id,
            "user",
            messages[-1]["content"],
            has_image=False,
            has_document=False,
            **(
                {
                    "blocks": await saved_selection_blocks(
                        conv_id,
                        request.selected_source_ids,
                        async_session_factory,
                        request.pinned_artifact,
                    )
                }
                if request.selected_source_ids
                else {}
            ),
        )

    # Capture for closure — these are used inside generate() which runs
    # after this function has already returned
    _conv_id = conv_id
    _resolved_model = resolved_model
    # The user's message — captured BEFORE generate() runs so the auto-
    # titler always sees the original text (not anything the agent loop
    # may have appended to the messages list).
    _user_msg_for_title = messages[-1]["content"] if messages else ""
    local_lookup = is_sources_command(_user_msg_for_title) or is_find_command(
        _user_msg_for_title
    )

    async def generate():
        _log("   🔄 generate() started — preparing conversation")
        # Mark this conversation's stream as active so the background
        # extraction queue knows to wait before running (KV-cache protection).
        if _conv_id:
            await mark_stream_active(str(_conv_id))
        chunk_count = 0
        request_start = time.monotonic()
        builder = _BlockBuilder()
        assistant_message_id: uuid.UUID | None = request.regenerate_message_id if _conv_id else None
        completion_status = "completed"

        # Title the conversation before the agent loop. This generator is
        # already owned by the buffered server-side stream, so the work keeps
        # running and remains reconnectable if the browser reloads here.
        if _conv_id and _user_msg_for_title and not local_lookup:
            try:
                new_title = await maybe_generate_and_save_title(
                    _conv_id,
                    _user_msg_for_title,
                )
                if new_title:
                    _log("   🏷️  conversation auto-titled: %r", new_title)
                    yield "data: " + json.dumps(
                        {"event": "conversation_title", "title": new_title}
                    ) + "\n\n"
            except Exception as e:
                _log("   ⚠️  auto-title failed (non-fatal): %s", e)

        _log("   🤖 entering agent loop")
        try:
            attachments = []
            if files:
                filenames = [
                    temporary_chats.attachment_filename(upload.filename)
                    for upload, image in files
                    if not image
                ]
                for filename in filenames:
                    yield "data: " + json.dumps(
                        {
                            "event": "document_digest_progress",
                            "filename": filename,
                            "stage": "started",
                            "percent": 0,
                            "details": "Processing document",
                        }
                    ) + "\n\n"
                try:
                    pages_read: asyncio.Queue = asyncio.Queue()
                    reading = asyncio.create_task(
                        session.attach(
                            files,
                            len(messages) - 1,
                            message_id=request.user_message_id,
                            progress=lambda *page: pages_read.put_nowait(page),
                        )
                    )
                    reading.add_done_callback(lambda _: pages_read.put_nowait(None))
                    try:
                        while (page := await pages_read.get()) is not None:
                            yield "data: " + json.dumps(
                                {
                                    "event": "document_digest_progress",
                                    "filename": page[0],
                                    "stage": "extracting_text",
                                    "percent": 10,
                                    "details": f"Reading scanned page {page[1]}",
                                }
                            ) + "\n\n"
                    finally:
                        if not reading.done():
                            reading.cancel()
                    attachments = await reading
                except Exception as exc:
                    faulty = getattr(exc, "filename", None)
                    for filename in [faulty] if faulty else filenames:
                        yield "data: " + json.dumps(
                            {
                                "event": "document_digest_error",
                                "filename": filename,
                                "error": (
                                    exc.detail
                                    if isinstance(exc, HTTPException)
                                    else "Document processing failed."
                                ),
                            }
                        ) + "\n\n"
                    raise
                for item in attachments:
                    if not item.image:
                        yield "data: " + json.dumps(
                            {
                                "event": "document_digest_done",
                                "filename": item.filename,
                                "document_id": str(item.id),
                                "total_chunks": len(item.chunks),
                                "total_images": 0,
                            }
                        ) + "\n\n"
            if (
                temporary
                and (request.regenerate_message_id or request.reuse_user_message_id)
                and session
            ):
                source_id = request.attachment_source_message_id or request.user_message_id
                attachments = [
                    item
                    for item in session.visible_attachments
                    if (
                        (item.message_id is not None and item.message_id == source_id)
                        or (item.message_id is None and item.message_index == len(messages) - 1)
                    )
                ]
            image_data = regeneration_images + [
                base64.b64encode(item.data).decode("ascii")
                for item in attachments
                if item.image
            ]
            source = (
                resume_coder_stream(str(_conv_id), str(request.resume_coder_task_id))
                if request.resume_coder_task_id
                else run_agent_stream(
                    messages=messages,
                    model=_resolved_model,
                    images=image_data or None,
                    **(
                        {
                            "temporary": True,
                            "temporary_chat": session,
                            "attachment_ids": (
                                [item.id for item in attachments if not item.image]
                                if any(not image for _, image in files)
                                or request.reuse_user_message_id
                                or request.regenerate_message_id
                                else None
                            ),
                        }
                        if temporary
                        else {}
                    ),
                    conversation_id=str(_conv_id) if _conv_id else None,
                    **(
                        {"selected_source_ids": request.selected_source_ids}
                        if request.selected_source_ids
                        else {}
                    ),
                    **(
                        {"pinned_artifact": request.pinned_artifact}
                        if request.pinned_artifact
                        else {}
                    ),
                )
            )
            async for chunk in source:
                chunk_count += 1
                if not temporary and is_debug() and chunk_count <= 5:
                    _log(
                        "   📦 yielding chunk #%d: %s",
                        chunk_count,
                        chunk[:200] if chunk else "(empty)",
                    )
                # Reconstruct ordered blocks from SSE events for DB persistence.
                data_str = chunk.strip()
                if data_str.startswith("data: "):
                    try:
                        parsed = json.loads(data_str[6:])
                        event_type = parsed.get("event")

                        if event_type == "thinking_start":
                            builder.on_thinking_start(parsed)

                        if event_type == "thinking" and parsed.get("thinking"):
                            builder.on_thinking_token(parsed["thinking"])

                        if (
                            event_type == "thinking_done"
                            and parsed.get("thinkingDuration") is not None
                        ):
                            builder.on_thinking_done(parsed["thinkingDuration"])

                        if event_type == "generation_done":
                            if parsed.get("generationDuration") is not None:
                                builder.on_generation_done(parsed["generationDuration"])
                            if _conv_id and builder.blocks:
                                assistant_message_id = (
                                    await _persist_assistant_snapshot(
                                        _conv_id,
                                        _resolved_model,
                                        builder,
                                        assistant_message_id,
                                        "streaming",
                                    )
                                )

                        if event_type == "persistence_checkpoint":
                            if _conv_id and builder.blocks:
                                assistant_message_id = (
                                    await _persist_assistant_snapshot(
                                        _conv_id,
                                        _resolved_model,
                                        builder,
                                        assistant_message_id,
                                        "streaming",
                                    )
                                )

                        if event_type == "message" and parsed.get("message", {}).get(
                            "content"
                        ):
                            builder.on_message_token(parsed["message"]["content"])

                        if event_type == "tool_call" and parsed.get("tool_call"):
                            tc = parsed["tool_call"]
                            tc_id = tc.get("id", "")
                            if tc.get("status") == "running":
                                builder.on_tool_call_start(tc)
                            else:
                                # completed or error — update existing block
                                updates = {k: v for k, v in tc.items() if k != "id"}
                                builder.on_tool_call_update(tc_id, updates)

                        if event_type == "rag_sources" and parsed.get("sources"):
                            tc_id = parsed.get("tool_call_id", "")
                            builder.on_rag_sources(tc_id, parsed["sources"])

                        if event_type == "error" and parsed.get("error"):
                            builder.on_error(str(parsed["error"]))
                            completion_status = "error"

                    except json.JSONDecodeError:
                        pass
                yield chunk
        except asyncio.CancelledError:
            completion_status = "interrupted"
            _log("   ⏹️ generate() interrupted by user")
        except Exception as e:
            import traceback

            _log("   ❌ generate() exception: %s\n%s", e, traceback.format_exc())
            logger.exception("Response generation failed")
            # A file that cannot be used is not a problem with the model.
            error = (
                e.detail
                if temporary and isinstance(e, HTTPException)
                else "Response generation failed. Check server logs."
            )
            builder.on_error(error)
            completion_status = "error"
            yield f"data: {json.dumps({'event': 'error', 'error': error})}\n\n"

        response_duration = round(time.monotonic() - request_start, 3)
        builder.generation_duration = response_duration
        full_assistant_content = builder.get_text_content()
        _log(
            "   ✅ generate() finished — total chunks=%d  blocks=%d  content_len=%d",
            chunk_count,
            len(builder.blocks),
            len(full_assistant_content),
        )

        # Finalize the same assistant row that was created after round one.
        if _conv_id and (builder.blocks or request.regenerate_message_id):
            assistant_message_id = await _persist_assistant_snapshot(
                _conv_id,
                _resolved_model,
                builder,
                assistant_message_id,
                completion_status,
            )

        if _conv_id and builder.blocks and not local_lookup:
            # Memory extraction — watermark check is inline (fast DB read),
            # the actual LLM extraction is enqueued to the background queue
            # which waits for stream idle before running. See
            # _maybe_run_memory_extraction() for details.
            try:
                if completion_status != "completed":
                    raise asyncio.CancelledError
                yield "data: " + json.dumps(
                    {
                        "event": "memory_extraction_start",
                    }
                ) + "\n\n"
                added, did_run, pending = await _maybe_run_memory_extraction(
                    _conv_id,
                    full_assistant_content,
                    messages,
                )
                yield "data: " + json.dumps(
                    {
                        "event": "memory_extraction_done",
                        "count": added,
                        "ran": did_run,
                        "pending": pending,
                    }
                ) + "\n\n"
            except asyncio.CancelledError:
                pass
            except Exception as e:
                _log("   ⚠️  memory extraction failed: %s", e)
                logger.exception("Memory extraction failed")
                yield (
                    "data: "
                    + json.dumps(
                        {
                            "event": "memory_extraction_done",
                            "count": 0,
                            "ran": False,
                            "error": "Memory extraction failed. Check server logs.",
                        }
                    )
                    + "\n\n"
                )

            # ── Conversation summarization for cross-session context ──
            # Runs after memory extraction. Summarizes the conversation
            # when it reaches a milestone (8+ messages) for future context.
            try:
                if completion_status == "completed":
                    async for activity in _stream_conversation_summary(
                        _conv_id, _resolved_model
                    ):
                        yield activity
            except Exception as e:
                _log("   ⚠️  conversation summarization failed (non-fatal): %s", e)

        # One authoritative end-to-end duration (model rounds + tools), also
        # stored on the assistant row above for identical reload rendering.
        yield "data: " + json.dumps(
            {"event": "response_duration", "duration": response_duration}
        ) + "\n\n"

        # Release the marker even if an interrupted turn produced no blocks.
        if _conv_id:
            await mark_stream_idle(str(_conv_id))

        # ── Record metrics for the chat request ──
        if request_start:
            elapsed = time.monotonic() - request_start
            app_metrics.chat_duration_seconds.labels(model=_resolved_model).observe(
                elapsed
            )
            app_metrics.chat_requests_total.labels(
                model=_resolved_model, status="success"
            ).inc()
            token_estimate = len(full_assistant_content) + sum(
                len(m.get("content", "")) for m in messages
            )
            app_metrics.chat_tokens_total.labels(model=_resolved_model).inc(
                int(token_estimate * 0.4)
            )

        if completion_status == "interrupted":
            yield "data: " + json.dumps({"event": "interrupted"}) + "\n\n"
        yield "data: [DONE]\n\n"

    async def temporary_source():
        if session.discarded or session.lock.locked():
            yield "data: " + json.dumps(
                {"event": "error", "error": "This temporary chat is busy."}
            ) + "\n\n"
            yield "data: [DONE]\n\n"
            return
        async with session.lock:
            session.active_message_ids = (
                set(request.active_message_ids) if request.active_message_ids is not None else None
            )
            try:
                async for chunk in generate():
                    yield chunk
            finally:
                if session.discarded:
                    temporary_chats.discard_session(session.id)

    if not _conv_id:
        return StreamingResponse(
            with_heartbeats(temporary_source() if session else generate()),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    try:
        active_stream = await start_stream(
            str(_conv_id),
            generate(),
            **(
                {"replace_existing": False}
                if request.resume_coder_task_id
                or request.regenerate_message_id
                or request.reuse_user_message_id
                else {}
            ),
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return StreamingResponse(
        active_stream.subscribe(),
        media_type="text/event-stream",
        headers={
            "X-Stream-ID": active_stream.stream_id,
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/stream/multipart")
async def chat_stream_multipart(
    messages: str = Form(...),
    model: Optional[str] = Form(None),
    model_override: Optional[str] = Form(None),
    conversation_id: Optional[str] = Form(None),
    images: List[UploadFile] = File(default=[]),
    documents: List[UploadFile] = File(default=[]),
    selected_source_ids: list[uuid.UUID] = Form(default=[], max_length=MAX_SELECTION),
    pinned_artifact: Annotated[Json[PinnedArtifact] | None, Form()] = None,
):
    """Stream chat with optional image and document uploads.

    This endpoint accepts multipart/form-data with:
    - messages: JSON string of [{role, content}, ...]
    - model: Optional model role/type/id
    - model_override: Optional model override from slash commands
    - conversation_id: Optional conversation ID for persistence
    - images: Image files (auto-invokes vision model)
    - documents: Document files (stored for future RAG, no processing yet)

    Same independent-session pattern as /chat/stream for DB persistence.
    No Depends(get_db) - we use async_session_factory explicitly.
    """
    _log(
        "🔵 POST /chat/stream/multipart  model=%s  model_override=%s  "
        "conv_id=%s  images=%d  docs=%d",
        model,
        model_override,
        conversation_id,
        len(images),
        len(documents),
    )

    # Parse messages
    try:
        parsed_messages = json.loads(messages)
        _log("   parsed_messages count=%d", len(parsed_messages))
    except json.JSONDecodeError:
        _log("   ⚠️  JSONDecodeError parsing messages, using raw string")
        parsed_messages = [{"role": "user", "content": messages}]

    # Keep the original human request distinct from later attachment context hints.
    trace_user_message = next(
        (
            m.get("content", "")
            for m in reversed(parsed_messages)
            if m.get("role") == "user"
        ),
        "",
    )

    raw_model = model_override or model or "default"
    _log("   raw_model=%s", raw_model)
    resolved_model = await model_prefs.resolve_chat_request_model(raw_model)
    _log("   resolved_model=%s", resolved_model)

    # Resolve conversation ID for persistence
    conv_id = None
    if conversation_id:
        try:
            conv_id = _parse_uuid(conversation_id)
            _log("   parsed conversation_id=%s", conv_id)
        except ValueError:
            _log("   ⚠️  invalid conversation_id=%s", conversation_id)

    # Encode images to base64
    image_b64_list = []
    image_buffers = []
    for img_file in images:
        content = await img_file.read()
        try:
            await asyncio.to_thread(check_image, content)
        except UnreadableFile as error:
            raise HTTPException(422, str(error)) from error
        b64 = base64.b64encode(content).decode("utf-8")
        image_b64_list.append(b64)
        image_buffers.append((img_file.filename, content))
        _log(
            "   encoded image: %s (%d bytes, %d b64 chars)",
            img_file.filename,
            len(content),
            len(b64),
        )

    # Process documents: digest synchronously into RAG with SSE progress.
    # Documents uploaded through chat are PRIVATE to this conversation —
    # they're retrievable only when the agent's rag_search tool fires from
    # this same conversation. (Public docs go through the Brain page.)
    doc_count = len(documents)
    if doc_count > 0:
        logger.info(
            "[chat] received %d document(s) for RAG digestion (conv=%s)",
            doc_count,
            conv_id,
        )
        _log("   documents received: %s", [d.filename for d in documents])

    # Read all file bytes up-front — UploadFile streams can't be re-read.
    # Store (filename, bytes) pairs so the SSE generator can re-use them.
    doc_buffers: List[tuple] = []
    for d in documents:
        try:
            buf = await d.read()
            doc_buffers.append((d.filename or "upload", buf))
        except Exception as e:
            logger.warning("[chat] failed to read uploaded doc %s: %s", d.filename, e)

    # Persist the user message EAGERLY using an independent session
    if conv_id and parsed_messages:
        message_id = await _persist_message(
            conv_id,
            "user",
            parsed_messages[-1]["content"],
            has_image=len(images) > 0,
            has_document=len(documents) > 0,
            image_count=len(images),
            document_count=len(documents),
            **(
                {
                    "blocks": await saved_selection_blocks(
                        conv_id,
                        selected_source_ids,
                        async_session_factory,
                        pinned_artifact,
                    )
                }
                if selected_source_ids
                else {}
            ),
        )

        if message_id and image_buffers:
            await save_images(conv_id, message_id, image_buffers)
    del image_buffers

    # Capture for closure
    _conv_id = conv_id
    _resolved_model = resolved_model
    # The user's message — captured BEFORE generate() runs, because the
    # document-digestion step appends a system hint to parsed_messages
    # inside the generator (which would otherwise become the last message).
    _user_msg_for_title = parsed_messages[-1]["content"] if parsed_messages else ""
    local_lookup = is_sources_command(trace_user_message) or is_find_command(
        trace_user_message
    )

    async def generate():
        dbg("   🔄 generate() started (multipart) — preparing conversation")
        # Mark this conversation's stream as active (KV-cache protection).
        if _conv_id:
            await mark_stream_active(str(_conv_id))
        chunk_count = 0
        request_start = time.monotonic()
        builder = _BlockBuilder()
        assistant_message_id: uuid.UUID | None = None
        completion_status = "completed"
        digested_doc_ids: list[uuid.UUID] = []
        # Track digested document filenames so we can inject a system
        # hint into the agent's messages telling it these files are now
        # searchable via rag_search. Without this hint the LLM doesn't
        # know it has fresh documents to look up.
        digested_doc_filenames: List[str] = []
        unread_files: List[str] = []

        # Keep the first-message lifecycle consistent with the JSON stream:
        # persist user → title conversation → process inputs → run agent.
        if _conv_id and _user_msg_for_title and not local_lookup:
            try:
                new_title = await maybe_generate_and_save_title(
                    _conv_id,
                    _user_msg_for_title,
                )
                if new_title:
                    _log("   🏷️  conversation auto-titled (multipart): %r", new_title)
                    yield "data: " + json.dumps(
                        {"event": "conversation_title", "title": new_title}
                    ) + "\n\n"
            except Exception as e:
                _log("   ⚠️  auto-title failed (non-fatal): %s", e)

        # ── Digest uploaded documents BEFORE running the agent loop.
        # This way the agent's rag_search tool can find the docs on the
        # very same turn. Each doc emits document_digest_* SSE events
        # in REAL TIME via an asyncio.Queue — the user sees progress
        # immediately in the chat conversation, not after digestion
        # completes.
        if doc_buffers and _conv_id:
            import asyncio as _asyncio

            for fname, fbytes in doc_buffers:
                progress_queue: _asyncio.Queue = _asyncio.Queue()
                _DONE_SENTINEL = object()

                def collect(p: "rag_service.DigestProgress", _f=fname) -> None:
                    try:
                        progress_queue.put_nowait(p)
                    except Exception as _e:
                        _log("   ⚠️  failed to enqueue progress event: %s", _e)

                _log("   📄 digesting %s (%d bytes) for RAG", fname, len(fbytes))

                # Digestion runs as a background task while we drain
                # progress events from the queue in real-time. This is
                # the same pattern as /documents/upload/stream.
                digestion_err: List[Optional[Exception]] = [None]
                digestion_doc: List[Optional[object]] = [None]

                async def run_digest(_f=fname, _b=fbytes):
                    try:
                        async with async_session_factory() as db:
                            doc = await rag_service.digest_document(
                                db,
                                file_bytes=_b,
                                filename=_f,
                                scope="private",
                                conversation_id=_conv_id,
                                progress=collect,
                            )
                            digestion_doc[0] = doc
                    except Exception as e:
                        digestion_err[0] = e
                    finally:
                        try:
                            progress_queue.put_nowait(_DONE_SENTINEL)
                        except Exception:
                            pass

                digest_task = _asyncio.create_task(run_digest())

                # Drain the queue and yield each progress event as an
                # SSE chunk in real-time. Loop until we see the sentinel.
                while True:
                    try:
                        item = await _asyncio.wait_for(
                            progress_queue.get(), timeout=0.1
                        )
                    except _asyncio.TimeoutError:
                        if digest_task.done():
                            break
                        continue
                    if item is _DONE_SENTINEL:
                        break
                    yield "data: " + json.dumps(
                        {
                            "event": "document_digest_progress",
                            "stage": item.stage,
                            "percent": item.percent,
                            "details": item.details,
                            "filename": fname,
                            "document_id": item.document_id,
                            "total_chunks": item.total_chunks,
                            "total_images": item.total_images,
                        }
                    ) + "\n\n"

                # Await the task to surface any exception
                try:
                    await digest_task
                except Exception as e:
                    _log("   ⚠️  digest task crashed for %s: %s", fname, e)

                if digestion_err[0] is not None:
                    e = digestion_err[0]
                    logger.exception("[chat] doc digestion failed for %s: %s", fname, e)
                    problem = (
                        str(e)
                        if isinstance(e, UnreadableFile)
                        else "Document processing failed. Check server logs."
                    )
                    known = isinstance(e, UnreadableFile)
                    unread_files.append(f"{fname}: {problem if known else 'Processing failed.'}")
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "event": "document_digest_error",
                                "filename": fname,
                                "error": problem,
                            }
                        )
                        + "\n\n"
                    )
                    continue

                if digestion_doc[0] is not None:
                    doc = digestion_doc[0]
                    digested_doc_ids.append(doc.id)
                    digested_doc_filenames.append(doc.filename)
                    yield "data: " + json.dumps(
                        {
                            "event": "document_digest_done",
                            "filename": fname,
                            "document_id": str(doc.id),
                            "total_chunks": doc.total_chunks,
                            "total_images": doc.total_images,
                        }
                    ) + "\n\n"

        # ── Inject a system hint about freshly-uploaded documents.
        # If we just digested any docs, prepend a user-role hint telling
        # the agent these files are now searchable via rag_search. This
        # dramatically increases the chance the LLM uses rag_search
        # proactively instead of answering from generic knowledge.
        if digested_doc_filenames:
            hint = (
                f"[System: The user just uploaded {len(digested_doc_filenames)} "
                f"document(s): {', '.join(digested_doc_filenames)}. "
                f"These are now indexed in your knowledge base. "
                f"If the user's question is about content in these files, "
                f"USE the rag_search tool to retrieve relevant excerpts "
                f"BEFORE answering. Do not answer from generic knowledge "
                f"when the documents may contain the specific information.]"
            )
            parsed_messages.append({"role": "user", "content": hint})
        if unread_files:
            # Without this, the model makes up what the file may say.
            hint = (
                "[System: The user attached files that could not be read, so you do not "
                f"know what they contain:\n{chr(10).join(unread_files)}\n"
                "If the question is about them, say so and give the reason. "
                "Do not guess their content.]"
            )
            parsed_messages.append({"role": "user", "content": hint})

        try:
            async for chunk in run_agent_stream(
                messages=parsed_messages,
                model=_resolved_model,
                images=image_b64_list if image_b64_list else None,
                conversation_id=str(_conv_id) if _conv_id else None,
                trace_user_message=trace_user_message,
                attachment_ids=digested_doc_ids if documents else None,
                **(
                    {"selected_source_ids": selected_source_ids}
                    if selected_source_ids
                    else {}
                ),
                **({"pinned_artifact": pinned_artifact} if pinned_artifact else {}),
            ):
                chunk_count += 1
                if is_debug() and chunk_count <= 5:
                    _log(
                        "   📦 yielding chunk #%d: %s",
                        chunk_count,
                        chunk[:200] if chunk else "(empty)",
                    )
                # Reconstruct ordered blocks from SSE events for DB persistence.
                data_str = chunk.strip()
                if data_str.startswith("data: "):
                    try:
                        parsed = json.loads(data_str[6:])
                        event_type = parsed.get("event")

                        if event_type == "thinking_start":
                            builder.on_thinking_start(parsed)

                        if event_type == "thinking" and parsed.get("thinking"):
                            builder.on_thinking_token(parsed["thinking"])

                        if (
                            event_type == "thinking_done"
                            and parsed.get("thinkingDuration") is not None
                        ):
                            builder.on_thinking_done(parsed["thinkingDuration"])

                        if event_type == "generation_done":
                            if parsed.get("generationDuration") is not None:
                                builder.on_generation_done(parsed["generationDuration"])
                            if _conv_id and builder.blocks:
                                assistant_message_id = (
                                    await _persist_assistant_snapshot(
                                        _conv_id,
                                        _resolved_model,
                                        builder,
                                        assistant_message_id,
                                        "streaming",
                                    )
                                )

                        if event_type == "persistence_checkpoint":
                            if _conv_id and builder.blocks:
                                assistant_message_id = (
                                    await _persist_assistant_snapshot(
                                        _conv_id,
                                        _resolved_model,
                                        builder,
                                        assistant_message_id,
                                        "streaming",
                                    )
                                )

                        if event_type == "message" and parsed.get("message", {}).get(
                            "content"
                        ):
                            builder.on_message_token(parsed["message"]["content"])

                        if event_type == "tool_call" and parsed.get("tool_call"):
                            tc = parsed["tool_call"]
                            tc_id = tc.get("id", "")
                            if tc.get("status") == "running":
                                builder.on_tool_call_start(tc)
                            else:
                                updates = {k: v for k, v in tc.items() if k != "id"}
                                builder.on_tool_call_update(tc_id, updates)

                        if event_type == "rag_sources" and parsed.get("sources"):
                            tc_id = parsed.get("tool_call_id", "")
                            builder.on_rag_sources(tc_id, parsed["sources"])

                        if event_type == "error" and parsed.get("error"):
                            builder.on_error(str(parsed["error"]))
                            completion_status = "error"

                    except json.JSONDecodeError:
                        pass
                yield chunk
        except asyncio.CancelledError:
            completion_status = "interrupted"
            dbg("   ⏹️ multipart generate() interrupted by user")
        except Exception as e:
            dbg("   ❌ generate() exception: %s", e)
            logger.exception("Multipart response generation failed")
            builder.on_error("Response generation failed. Check server logs.")
            completion_status = "error"
            yield f"data: {json.dumps({'event': 'error', 'error': 'Response generation failed. Check server logs.'})}\n\n"

        response_duration = round(time.monotonic() - request_start, 3)
        builder.generation_duration = response_duration
        full_assistant_content = builder.get_text_content()
        _log(
            "   ✅ generate() finished (multipart) — total chunks=%d  "
            "blocks=%d  content_len=%d",
            chunk_count,
            len(builder.blocks),
            len(full_assistant_content),
        )

        # Finalize the same assistant row that was created after round one.
        if _conv_id and builder.blocks:
            assistant_message_id = await _persist_assistant_snapshot(
                _conv_id,
                _resolved_model,
                builder,
                assistant_message_id,
                completion_status,
            )

        if _conv_id and builder.blocks and not local_lookup:
            # Memory extraction — watermark check inline, LLM extraction
            # enqueued to background queue (KV-cache protection).
            try:
                if completion_status != "completed":
                    raise asyncio.CancelledError
                yield "data: " + json.dumps(
                    {
                        "event": "memory_extraction_start",
                    }
                ) + "\n\n"
                added, did_run, pending = await _maybe_run_memory_extraction(
                    _conv_id,
                    full_assistant_content,
                    parsed_messages,
                )
                yield "data: " + json.dumps(
                    {
                        "event": "memory_extraction_done",
                        "count": added,
                        "ran": did_run,
                        "pending": pending,
                    }
                ) + "\n\n"
            except asyncio.CancelledError:
                pass
            except Exception as e:
                _log("   ⚠️  memory extraction failed (multipart): %s", e)
                logger.exception("Multipart memory extraction failed")
                yield (
                    "data: "
                    + json.dumps(
                        {
                            "event": "memory_extraction_done",
                            "count": 0,
                            "ran": False,
                            "error": "Memory extraction failed. Check server logs.",
                        }
                    )
                    + "\n\n"
                )

            # ── Conversation summarization for cross-session context ──
            try:
                if completion_status == "completed":
                    async for activity in _stream_conversation_summary(
                        _conv_id, _resolved_model
                    ):
                        yield activity
            except Exception as e:
                _log("   ⚠️  summarization failed (non-fatal): %s", e)

        yield "data: " + json.dumps(
            {"event": "response_duration", "duration": response_duration}
        ) + "\n\n"

        # Release the marker even if an interrupted turn produced no blocks.
        if _conv_id:
            await mark_stream_idle(str(_conv_id))

        # ── Record metrics for the multipart chat request ──
        if request_start:
            elapsed = time.monotonic() - request_start
            app_metrics.chat_duration_seconds.labels(model=_resolved_model).observe(
                elapsed
            )
            app_metrics.chat_requests_total.labels(
                model=_resolved_model, status="success"
            ).inc()
            token_estimate = len(full_assistant_content) + sum(
                len(m.get("content", "")) for m in parsed_messages
            )
            app_metrics.chat_tokens_total.labels(model=_resolved_model).inc(
                int(token_estimate * 0.4)
            )

        if completion_status == "interrupted":
            yield "data: " + json.dumps({"event": "interrupted"}) + "\n\n"
        yield "data: [DONE]\n\n"

    if not _conv_id:
        return StreamingResponse(
            with_heartbeats(generate()),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    try:
        active_stream = await start_stream(str(_conv_id), generate())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return StreamingResponse(
        active_stream.subscribe(),
        media_type="text/event-stream",
        headers={
            "X-Stream-ID": active_stream.stream_id,
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/stream/{conversation_id}/stop")
async def stop_chat_stream(conversation_id: str):
    """Explicitly interrupt the active agent turn for a conversation."""
    try:
        normalized = str(_parse_uuid(conversation_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid conversation ID") from exc
    if not await stop_stream(normalized):
        raise HTTPException(status_code=404, detail="No active stream")
    return {"stopping": True}


@router.get("/chat/stream/{conversation_id}/events")
async def resume_chat_stream(conversation_id: str, after: int | None = None):
    """Reconnect to a buffered agent stream without restarting the turn."""
    try:
        normalized = str(_parse_uuid(conversation_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid conversation ID") from exc
    stream = get_stream(normalized)
    if stream is None or (stream.done and after is None):
        raise HTTPException(status_code=404, detail="No resumable stream")
    # Preserve DB-rendered blocks and deliver only the unpersisted live tail.
    cursor = stream.persisted_through if after is None else after
    return StreamingResponse(
        stream.subscribe(after=cursor),
        media_type="text/event-stream",
        headers={
            "X-Stream-Cursor": str(max(0, cursor)),
            "X-Stream-ID": stream.stream_id,
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ─── Conversation CRUD ───────────────────────────────────────────────


@router.get("/conversations")
async def list_conversations(
    limit: int = 50,
    offset: int = 0,
    archived: Optional[bool] = None,
    q: str = "",
    db: AsyncSession = Depends(get_db),
):
    """List conversations.

    Ordering: pinned conversations first (most recently pinned at the top),
    then by most recently updated.

    ``archived`` query param filters the result:
      * omitted — all conversations
      * ``false`` — only active conversations (sidebar main list)
      * ``true``  — only archived conversations (sidebar "Archived" section)

    ``q`` keeps the conversations whose title contains it.
    """
    dbg(
        "🔵 GET /conversations  limit=%d  offset=%d  archived=%s",
        limit,
        offset,
        archived,
    )
    convs = await conv_service.list_conversations(
        db, limit=limit, offset=offset, archived=archived, query=q
    )
    dbg("   returning %d conversations", len(convs))
    return {
        "conversations": [await conv_service.conversation_to_dict(c) for c in convs]
    }


@router.post("/conversations")
async def create_conversation(
    title: str = DEFAULT_TITLE,
    model: Optional[str] = None,
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Create a new conversation."""
    dbg("🔵 POST /conversations  title=%s  model=%s", title, model)
    if project_id is not None and await db.get(Project, project_id, with_for_update=True) is None:
        raise HTTPException(404, "Project not found.")
    options = {"project_id": project_id} if project_id is not None else {}
    conv = await conv_service.create_conversation(db, title=title, model=model, **options)
    result = await conv_service.conversation_to_dict(conv)
    dbg("   created conversation id=%s", result.get("id"))
    return result


class ChatProjectMembership(BaseModel):
    project_id: uuid.UUID | None


@router.put("/conversations/{conversation_id}/project")
async def set_conversation_project(
    conversation_id: uuid.UUID,
    body: ChatProjectMembership,
    db: AsyncSession = Depends(get_db),
):
    if (
        body.project_id is not None
        and await db.get(Project, body.project_id, with_for_update=True) is None
    ):
        raise HTTPException(404, "Project not found.")
    conversation = await db.get(Conversation, conversation_id, with_for_update=True)
    if conversation is None or conversation.is_notebook:
        raise HTTPException(404, "Chat not found.")
    conversation.project_id = body.project_id
    await db.flush()
    return await conv_service.conversation_to_dict(conversation)


@router.post("/chat/temporary/{temporary_id}/discard", status_code=204)
async def discard_temporary_chat(temporary_id: uuid.UUID):
    session = temporary_chats.get_session(temporary_id, create=False)
    if session:
        session.discarded = True
        if not session.lock.locked():
            temporary_chats.discard_session(temporary_id)
    return Response(status_code=204)


@router.get("/chat/{conversation_id}/command-sources")
async def chat_command_sources(conversation_id: uuid.UUID, temporary: bool = False):
    if temporary:
        session = temporary_chats.get_session(conversation_id, create=False)
        return (
            await list_sources(None, None, session)
            if session and not session.discarded
            else []
        )
    async with async_session_factory() as db:
        return await list_sources(db, conversation_id)


@router.get("/chat/temporary/{temporary_id}/documents/{document_id}/thumbnail")
async def temporary_document_thumbnail(temporary_id: uuid.UUID, document_id: uuid.UUID):
    session = temporary_chats.get_session(temporary_id, create=False)
    attachment = (
        next(
            (
                item
                for item in session.attachments
                if item.id == document_id and not item.image
            ),
            None,
        )
        if session and not session.discarded
        else None
    )
    if attachment is None:
        raise HTTPException(404, "Temporary document not found")

    if attachment.thumbnail is None:
        # Preview work uses its own scratch directory so saving or discarding
        # the chat can safely proceed while the thumbnail renders.
        with TemporaryDirectory(prefix="realopen-document-preview-") as directory:
            path = confined_path(
                Path(directory), "document" + Path(attachment.filename).suffix
            )
            await asyncio.to_thread(path.write_bytes, attachment.data)
            attachment.thumbnail = await render_document_thumbnail(path)
    if attachment.thumbnail is None:
        raise HTTPException(404, "Document thumbnail unavailable")
    return Response(
        attachment.thumbnail,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/chat/temporary/{temporary_id}/reports/{report_id}")
async def temporary_report_download(temporary_id: uuid.UUID, report_id: uuid.UUID):
    session = temporary_chats.get_session(temporary_id, create=False)
    report = session.reports.get(str(report_id)) if session else None
    if not report:
        raise HTTPException(404, "Temporary report not found")
    try:
        path = confined_path(session.reports_dir(), Path(report["file_path"]).name)
    except ValueError:
        raise HTTPException(404, "Temporary report file not found") from None
    if not path.is_file():
        raise HTTPException(404, "Temporary report file not found")
    return FileResponse(
        path, filename=report["filename"], headers={"Cache-Control": "no-store"}
    )


class TemporaryChatBlock(BaseModel):
    type: Literal["thinking", "text", "error", "tool_call"]
    content: str | None = None
    tool_call: dict[str, Any] | None = None
    duration: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class TemporaryChatMessage(BaseModel):
    client_id: str | None = Field(default=None, min_length=1, max_length=128)
    parent_client_id: str | None = Field(default=None, min_length=1, max_length=128)
    branch_leaf_client_id: str | None = Field(default=None, min_length=1, max_length=128)
    attachment_source_client_id: str | None = Field(default=None, min_length=1, max_length=128)
    role: Literal["user", "assistant"]
    content: str
    model: str | None = Field(default=None, max_length=100)
    modality: Literal["voice", "text"] | None = None
    has_image: bool = False
    has_document: bool = False
    image_count: int = Field(default=0, ge=0)
    document_count: int = Field(default=0, ge=0)
    blocks: list[TemporaryChatBlock] | None = None
    selected_source_ids: list[uuid.UUID] = Field(
        default_factory=list, max_length=MAX_SELECTION
    )
    deliverables: list[dict[str, Any]] | None = None
    generation_duration: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    completion_status: Literal["completed", "interrupted", "error"] = "completed"
    response_versions: list[dict[str, Any]] | None = None
    response_version_index: int | None = Field(default=None, ge=0)


class SaveTemporaryChat(BaseModel):
    active_leaf_client_id: str | None = Field(default=None, min_length=1, max_length=128)
    id: uuid.UUID
    title: str = Field(min_length=1, max_length=255)
    model: str | None = Field(default=None, max_length=100)
    messages: list[TemporaryChatMessage] = Field(min_length=1)


@router.post("/conversations/import-temporary")
async def save_temporary_chat(
    body: SaveTemporaryChat, db: AsyncSession = Depends(get_db)
):
    """Save the entire transcript in one transaction. Retrying the same ID is safe."""
    try:
        active_leaf = validate_import_graph(body.messages, body.active_leaf_client_id)
    except ValueError:
        raise HTTPException(422, "Invalid temporary conversation branch tree") from None
    session = temporary_chats.get_session(body.id, create=False)
    if session and session.lock.locked():
        raise HTTPException(409, "Finish the current turn before saving this chat")

    async def save():
        written = []
        written_files = []
        try:
            created = await db.scalar(
                insert(Conversation)
                .values(id=body.id, title=body.title, model=body.model)
                .on_conflict_do_nothing(index_elements=[Conversation.id])
                .returning(Conversation.id)
            )
            if created:
                if session is None or session.discarded:
                    raise HTTPException(
                        410, "Temporary chat staging is no longer available"
                    )
                rows = []
                message_ids = {}
                sources = (
                    await list_sources(None, None, session)
                    if any(message.selected_source_ids for message in body.messages)
                    else []
                )
                graph_ids = (
                    {message.client_id: uuid.uuid4() for message in body.messages}
                    if active_leaf is not None
                    else {}
                )
                imported_at = datetime.utcnow()
                for index, message in enumerate(body.messages):
                    values = message.model_dump(exclude={"selected_source_ids", *GRAPH_FIELDS})
                    if message.role == "user" and message.selected_source_ids:
                        values["blocks"] = selection_blocks(
                            message.selected_source_ids, sources
                        )
                    if active_leaf is not None:
                        row = Message(
                            id=graph_ids[message.client_id],
                            conversation_id=body.id,
                            parent_message_id=graph_ids.get(message.parent_client_id),
                            branch_leaf_message_id=graph_ids.get(message.branch_leaf_client_id),
                            attachment_source_message_id=graph_ids.get(
                                message.attachment_source_client_id
                            ),
                            created_at=imported_at + timedelta(microseconds=index),
                            **values,
                        )
                        db.add(row)
                        message_ids[message.client_id] = row.id
                    else:
                        row = await conv_service.add_message(db, body.id, **values)
                    message_ids[index] = row.id
                    rows.append(row)
                if active_leaf is not None:
                    await db.flush()
                    conversation = await db.get(Conversation, body.id)
                    conversation.active_leaf_message_id = graph_ids[active_leaf]
                    await db.flush()
                if session:
                    await session.save_attachments(db, message_ids, written)
                    await session.save_memories(db)
                    reports = await session.save_reports(db, written_files)
                    outputs = await session.save_outputs(db)

                    def saved_text(content):
                        if isinstance(content, str):
                            for report_id, report in reports.items():
                                content = content.replace(
                                    f"/api/chat/temporary/{body.id}/reports/{report_id}",
                                    report["download_url"],
                                )
                        return content

                    def saved_version(value):
                        if isinstance(value, list):
                            return [saved_version(item) for item in value]
                        if isinstance(value, dict):
                            if value.get("temporary_output_id") in outputs:
                                return outputs[value["temporary_output_id"]]
                            if value.get("report_id") in reports:
                                return reports[value["report_id"]]
                            return {key: saved_version(item) for key, item in value.items()}
                        return saved_text(value)

                    for row in rows:
                        if getattr(row, "response_versions", None):
                            row.response_versions = saved_version(row.response_versions)
                        row.content = saved_text(row.content)
                        for block in row.blocks or []:
                            if block.get("content"):
                                block["content"] = saved_text(block["content"])
                            tool = block.get("tool_call") or {}
                            if tool.get("output"):
                                tool["output"] = saved_text(tool["output"])
                            if "genResults" in tool:
                                tool["genResults"] = [
                                    outputs.get(
                                        item.get("temporary_output_id"),
                                        reports.get(item.get("report_id"), item),
                                    )
                                    for item in tool["genResults"]
                                ]
                        if row.blocks:
                            flag_modified(row, "blocks")
                        if row.deliverables:
                            row.deliverables = [
                                reports.get(item.get("report_id"), item)
                                for item in row.deliverables
                            ]
            conversation = await conv_service.get_conversation(db, body.id)
            saved_messages = await conv_service.get_messages(
                db, body.id, limit=len(body.messages)
            )
            result = {
                "conversation": await conv_service.conversation_to_dict(conversation),
                "messages": await _messages_with_images(db, body.id, saved_messages),
            }
            await db.commit()
        except BaseException:
            await db.rollback()
            for ident in written:
                await asyncio.to_thread(
                    shutil.rmtree, rag_service.get_document_dir(ident), True
                )
            for path in written_files:
                await asyncio.to_thread(path.unlink, missing_ok=True)
            raise
        temporary_chats.discard_session(body.id)
        return result

    if session:
        async with session.lock:
            return await save()
    return await save()


async def _messages_with_images(db, conversation_id, messages):
    versions = await chat_branches.prompt_versions(db, conversation_id, messages)
    image_message_ids = [
        getattr(message, "attachment_source_message_id", None) or message.id
        for message in messages
        if message.role == "user" and message.has_image
    ]
    attachments = {}
    if image_message_ids:
        rows = await db.execute(
            select(Document.message_id, Document.id, Document.original_filename)
            .where(
                Document.conversation_id == conversation_id,
                Document.message_id.in_(image_message_ids),
                Document.mime_type.startswith("image/"),
            )
            .order_by(Document.created_at, Document.id)
        )
        for message_id, document_id, filename in rows:
            attachments.setdefault(message_id, []).append(
                {"id": str(document_id), "filename": filename}
            )
    result = []
    for message in messages:
        item = await conv_service.message_to_dict(message)
        source_id = getattr(message, "attachment_source_message_id", None) or message.id
        if source_id in attachments:
            item["imageAttachments"] = attachments[source_id]
        if str(message.id) in versions:
            item["promptVersions"] = versions[str(message.id)]
        result.append(item)
    return result


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get a conversation with its messages."""
    dbg("🔵 GET /conversations/%s", conversation_id)
    conv_id = _parse_uuid(conversation_id)
    conv = await conv_service.get_conversation(db, conv_id)
    if not conv:
        dbg("   ⚠️  conversation not found: %s", conversation_id)
        raise HTTPException(status_code=404, detail="Conversation not found")

    msgs = await conv_service.get_messages(db, conv_id)
    dbg("   returning conversation with %d messages", len(msgs))
    return {
        "conversation": await conv_service.conversation_to_dict(conv),
        "messages": await _messages_with_images(db, conv_id, msgs),
    }


class EditUserMessage(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)


class UserBranchSelection(BaseModel):
    message_id: uuid.UUID


@router.post("/conversations/{conversation_id}/messages/{message_id}/edit")
async def edit_user_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: EditUserMessage,
    db: AsyncSession = Depends(get_db),
):
    await chat_branches.edit_user_message(db, conversation_id, message_id, body.content)
    messages = await conv_service.get_messages(db, conversation_id)
    result = await _messages_with_images(db, conversation_id, messages)
    # The next request may immediately start a reply on this selected path.
    await db.commit()
    return result


@router.patch("/conversations/{conversation_id}/messages/{message_id}/branch")
async def select_user_branch(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: UserBranchSelection,
    db: AsyncSession = Depends(get_db),
):
    await chat_branches.select_user_branch(db, conversation_id, message_id, body.message_id)
    messages = await conv_service.get_messages(db, conversation_id)
    result = await _messages_with_images(db, conversation_id, messages)
    # The next request may immediately start a reply on this selected path.
    await db.commit()
    return result


class ResponseVersionSelection(BaseModel):
    index: int = Field(ge=0)


@router.patch("/conversations/{conversation_id}/messages/{message_id}/version")
async def select_response_version(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: ResponseVersionSelection,
    db: AsyncSession = Depends(get_db),
):
    stream = get_stream(str(conversation_id))
    if stream and not stream.done:
        raise HTTPException(409, "Wait for the current response to finish")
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
    if body.index > len(message.response_versions or []):
        raise HTTPException(400, "Response version not found")
    message.response_version_index = body.index
    await db.flush()
    return await conv_service.message_to_dict(message)


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a conversation, with the files of its private documents.

    Files made by the assistant stay in the Workspace, which lists them itself.
    """
    dbg("🔵 DELETE /conversations/%s", conversation_id)
    conv_id = _parse_uuid(conversation_id)
    documents = list(
        await db.scalars(select(Document.id).where(Document.conversation_id == conv_id))
    )
    # Checks first whether the chat can be deleted at all.
    await conv_service.delete_conversation(db, conv_id)
    await db.commit()
    # Nobody can read the rest of an answer that is still being written.
    await stop_stream(str(conv_id))
    for ident in documents:
        await asyncio.to_thread(
            shutil.rmtree, rag_service.get_document_dir(ident), True
        )
    dbg("   deleted conversation %s", conversation_id)
    return {"status": "deleted"}


@router.patch("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    title: Optional[str] = None,
    pinned: Optional[bool] = None,
    archived: Optional[bool] = None,
    db: AsyncSession = Depends(get_db),
):
    """Update a conversation.

    Supports rename (``title``), pin/unpin (``pinned``) and
    archive/unarchive (``archived``) — all as optional query params; only
    the params that are passed are applied. Powers the sidebar's
    per-conversation three-dots menu.
    """
    dbg(
        "🔵 PATCH /conversations/%s  title=%s  pinned=%s  archived=%s",
        conversation_id,
        title,
        pinned,
        archived,
    )
    conv_id = _parse_uuid(conversation_id)

    if title:
        await conv_service.update_conversation_title(db, conv_id, title)

    if pinned is not None or archived is not None:
        found = await conv_service.set_conversation_flags(
            db, conv_id, pinned=pinned, archived=archived
        )
        if not found:
            dbg("   ⚠️  conversation not found: %s", conversation_id)
            raise HTTPException(status_code=404, detail="Conversation not found")

    conv = await conv_service.get_conversation(db, conv_id)
    dbg("   updated conversation %s", conversation_id)
    return {
        "status": "updated",
        "conversation": (
            await conv_service.conversation_to_dict(conv) if conv else None
        ),
    }


# ─── Past-conversation search ────────────────────────────────────────


@router.post("/conversations/search")
async def search_past_conversations(
    query: str,
    exclude_conversation_id: Optional[str] = None,
    limit: int = 10,
):
    """Search past conversation transcripts by keyword.

    Uses PostgreSQL tsvector + ts_rank_cd on messages.content for fast
    BM25-ranked search. Returns matching messages with their source
    conversation title, role, snippet, and rank.

    This endpoint powers the Brain page's past-conversations search UI
    and is also callable by the LLM via the search_past_conversations tool.
    """
    from app.services.chat.session_search import search_past_messages

    try:
        async with async_session_factory() as db:
            results = await search_past_messages(
                db,
                query=query,
                limit=limit,
                exclude_conversation_id=exclude_conversation_id,
            )
        return {
            "results": results,
            "total": len(results),
            "query": query,
        }
    except Exception as e:
        _log("past-conversation search failed: %s", e)
        logger.exception("Past-conversation search failed")
        raise HTTPException(
            status_code=500, detail="Conversation search failed. Check server logs."
        ) from e


# ─── Models endpoint ─────────────────────────────────────────────────


@router.get("/models")
async def list_models():
    """List available Ollama models (pulled on host)."""
    dbg("🔵 GET /models  ollama_url=%s", settings.OLLAMA_BASE_URL)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            response.raise_for_status()
            data = response.json()
            model_count = len(data.get("models", []))
            dbg("   Ollama returned %d models", model_count)
            return data
    except httpx.ConnectError:
        dbg("   ❌ Cannot connect to Ollama at %s", settings.OLLAMA_BASE_URL)
        return {"models": [], "error": "Ollama not reachable"}


# ─── Helpers ─────────────────────────────────────────────────────────


def _parse_uuid(s: str) -> "uuid.UUID":
    """Parse a UUID string, raising ValueError if invalid."""
    return uuid.UUID(s)

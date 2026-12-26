"""Which documents of a chat hold tables, and the tables of one of them."""

import asyncio
import json
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

from sqlalchemy import and_, exists, func, or_, select

from app.db.models import Document, DocumentChunk
from app.db.session import async_session_factory
from app.learn.notebooks import selected_document_ids
from app.services.artifacts.excel_recalc import with_results
from app.services.documents.data_tables import DataTable, tables_in
from app.services.documents.extraction import extract
from app.services.retrieval import rag

SHEETS = ("xlsx", "xlsm", "xls", "ods", "csv", "tsv")
_MAX_FILE = 50 * 1024 * 1024
_KEPT = 8
_cache: "OrderedDict[tuple, List[DataTable]]" = OrderedDict()


@dataclass
class Source:
    id: uuid.UUID
    filename: str
    path: Optional[Path] = None
    data: Optional[bytes] = None  # a file of a temporary chat, which is never saved
    changed: Any = None
    attachment: Any = None  # keeps its tables, which so disappear with the temporary chat


async def sources_with_tables(
    db, conversation_id: Optional[uuid.UUID], document_ids: Optional[List[uuid.UUID]]
) -> List[Source]:
    """The documents that a search in this chat could read, if they hold a table."""
    if document_ids is not None:
        allowed = Document.id.in_(document_ids)
    elif conversation_id:
        allowed = or_(
            Document.scope == "public",
            and_(Document.scope == "private", Document.conversation_id == conversation_id),
        )
    else:
        allowed = Document.scope == "public"
    extension = func.lower(func.substring(Document.filename, r"\.([^.]+)$"))
    table = exists().where(
        DocumentChunk.document_id == Document.id,
        DocumentChunk.chunk_type == "text",
        DocumentChunk.text.like("%| --- |%"),
    )
    found = await db.scalars(
        select(Document)
        .where(allowed, Document.digestion_status == "ready", or_(extension.in_(SHEETS), table))
        .order_by(Document.created_at.desc())
    )
    return [
        Source(
            doc.id, doc.filename, rag.resolve_document_path(doc.file_path), changed=doc.updated_at
        )
        for doc in found.all()
        if doc.file_path
    ]


def temporary_sources(chat, document_ids) -> List[Source]:
    return [
        Source(item.id, item.filename, data=item.data, attachment=item)
        for item in chat.visible_attachments
        if not item.image
        and (document_ids is None or item.id in document_ids)
        and (
            rag.get_file_extension(item.filename) in SHEETS
            or any("| --- |" in chunk.text for _, chunk in item.chunks)
        )
    ]


async def outline(sources: List[Source]) -> str:
    """The table and column names of a few documents, so that a query can use them at once."""
    if len(sources) > 3:
        return ""
    lines = []
    for source in sources:
        for table in (await tables_of(source))[:6]:
            columns = ", ".join(f"{column.name} {column.kind}" for column in table.columns[:30])
            lines.append(f'{source.filename}: {table.name}({columns}), title "{table.title}"')
    return "\n".join(lines)


async def readable_sources(conversation_id, document_ids, temporary_chat=None) -> List[Source]:
    """The same documents that rag_search may read in this chat."""
    if document_ids is not None and not document_ids:
        return []
    if temporary_chat:
        return temporary_sources(temporary_chat, document_ids)
    try:
        chat = uuid.UUID(str(conversation_id)) if conversation_id else None
    except ValueError:
        chat = None
    async with async_session_factory() as db:
        if document_ids is None:
            document_ids = await selected_document_ids(db, chat)
        return await sources_with_tables(db, chat, document_ids)


async def _pages(source: Source) -> List[tuple]:
    if source.data is not None:
        data = source.data
        if source.filename.lower().endswith((".xlsx", ".xlsm")):
            data = await with_results(data)
        result = await rag.extract_content_async(data, source.filename)
        return [(page.page_number, page.text) for page in result.pages]
    # Text that was read from scans took minutes, so it is not read again.
    saved = source.path.parent / "extraction.json"
    is_sheet = rag.get_file_extension(source.filename) in SHEETS
    if not is_sheet and saved.is_file():
        snapshot = await asyncio.to_thread(lambda: json.loads(saved.read_text(encoding="utf-8")))
        return [
            (section.get("page") or section.get("slide") or 1, section["content"])
            for section in snapshot["sections"]
        ]
    if not source.path.is_file():
        raise ValueError("The file of this document is missing.")
    if source.path.stat().st_size > _MAX_FILE:
        raise ValueError("Tables can be read from files up to 50 MB.")
    result, _ = await extract(await asyncio.to_thread(source.path.read_bytes), source.filename)
    return [(page.page_number, page.text) for page in result.pages]


async def tables_of(source: Source) -> List[DataTable]:
    """The tables of a document. The last ones stay in memory for the next query."""
    key = (source.id, source.changed)
    if source.data is None and key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    if (kept := getattr(source.attachment, "tables", None)) is not None:
        return kept
    pages = await _pages(source)
    tables = await asyncio.to_thread(tables_in, pages, source.filename)
    if source.attachment is not None:
        source.attachment.tables = tables
    elif source.data is None:
        _cache[key] = tables
        while len(_cache) > _KEPT:
            _cache.popitem(last=False)
    return tables

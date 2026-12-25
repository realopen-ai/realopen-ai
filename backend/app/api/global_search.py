"""Search the local workspace from a single navigation dialog."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Artifact, Conversation, Document, Notebook, Project, StudyNote
from app.db.session import get_db
from app.services.chat.session_search import excerpt, search_past_messages

router = APIRouter(tags=["search"])
SearchKind = Literal["chats", "projects", "documents", "artifacts", "notes"]
ALL_LIMIT = 6
CATEGORY_LIMIT = 20
SNIPPET_SIZE = 240


async def search_items(db, model, title, query, limit, *conditions):
    rows = await db.execute(
        select(model.id, title)
        .where(title.icontains(query, autoescape=True), *conditions)
        .order_by(title.istartswith(query, autoescape=True).desc(), title, model.id)
        .limit(limit)
    )
    return [{"id": str(ident), "title": name} for ident, name in rows]


async def search_chats(db, query, limit):
    titles = await search_items(db, Conversation, Conversation.title, query, limit)
    matches = await search_past_messages(db, query, limit=limit, one_per_conversation=True)
    snippets = {match["conversation_id"]: match["content_snippet"] for match in matches}
    ids = list(
        dict.fromkeys(
            [
                *(uuid.UUID(item["id"]) for item in titles),
                *(uuid.UUID(ident) for ident in snippets),
            ]
        )
    )[:limit]
    if not ids:
        return []

    rows = await db.execute(
        select(Conversation.id, Conversation.title, Project.name, Notebook.id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .outerjoin(Notebook, Notebook.conversation_id == Conversation.id)
        .where(Conversation.id.in_(ids))
    )
    chats = {
        ident: {
            "id": str(ident),
            "title": title or "",
            "project_name": project_name,
            "notebook_id": str(notebook_id) if notebook_id else None,
            "snippet": snippets.get(str(ident)),
        }
        for ident, title, project_name, notebook_id in rows
    }
    return [chats[ident] for ident in ids if ident in chats]


async def search_documents(db, query, limit):
    rows = await db.execute(
        select(Document.id, Document.filename)
        .where(
            or_(
                Document.filename.icontains(query, autoescape=True),
                Document.original_filename.icontains(query, autoescape=True),
            )
        )
        .order_by(
            Document.filename.istartswith(query, autoescape=True).desc(),
            Document.filename,
            Document.id,
        )
        .limit(limit)
    )
    return [{"id": str(ident), "title": filename} for ident, filename in rows]


async def search_notes(db, query, limit):
    in_text = StudyNote.content.icontains(query, autoescape=True)
    in_title = StudyNote.title.icontains(query, autoescape=True)
    rows = await db.execute(
        select(StudyNote.id, StudyNote.title, case((in_text, StudyNote.content)))
        .where(or_(in_title, in_text))
        .order_by(
            StudyNote.title.istartswith(query, autoescape=True).desc(),
            in_title.desc(),
            StudyNote.title,
            StudyNote.id,
        )
        .limit(limit)
    )
    return [
        {
            "id": str(ident),
            "title": title,
            "snippet": excerpt(content, query, SNIPPET_SIZE) if content else None,
        }
        for ident, title, content in rows
    ]


@router.get("/search")
async def global_search(
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[str, Query(min_length=1, max_length=200)],
    kind: SearchKind | None = None,
):
    query = q.strip()
    if not query:
        return {"groups": {}}

    limit = CATEGORY_LIMIT if kind else ALL_LIMIT
    groups = {}
    if kind in (None, "projects"):
        groups["projects"] = await search_items(db, Project, Project.name, query, limit)
    if kind in (None, "documents"):
        groups["documents"] = await search_documents(db, query, limit)
    if kind in (None, "artifacts"):
        groups["artifacts"] = await search_items(
            db, Artifact, Artifact.title, query, limit, Artifact.document_id.is_(None)
        )
    if kind in (None, "notes"):
        groups["notes"] = await search_notes(db, query, limit)
    if kind in (None, "chats"):
        groups["chats"] = await search_chats(db, query, limit)
    return {"groups": groups}

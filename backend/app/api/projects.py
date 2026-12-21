"""Manage Projects, chat membership, and shared Workspace documents."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Document, Project, ProjectDocument
from app.db.session import get_db
from app.services.chat import conversations, projects
from app.services.retrieval.rag import document_to_dict

router = APIRouter(prefix="/projects", tags=["projects"])

Database = Annotated[AsyncSession, Depends(get_db)]


class ProjectSettings(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, max_length=8000)] = ""


def project_response(project):
    return {"id": str(project.id), "name": project.name, "instructions": project.instructions}


async def require_project(db, project_id, *, lock=False):
    project = await db.get(Project, project_id, with_for_update=lock)
    if project is None:
        raise HTTPException(404, "Project not found.")
    return project


@router.get("")
async def list_projects(db: Database):
    rows = await db.scalars(select(Project).order_by(Project.created_at.desc(), Project.id))
    return {"projects": [project_response(project) for project in rows]}


@router.post("", status_code=201)
async def create_project(body: ProjectSettings, db: Database):
    project = Project(**body.model_dump())
    db.add(project)
    await db.flush()
    return project_response(project)


@router.patch("/{project_id}")
async def update_project(project_id: uuid.UUID, body: ProjectSettings, db: Database):
    project = await require_project(db, project_id, lock=True)
    project.name = body.name
    project.instructions = body.instructions
    return project_response(project)


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: uuid.UUID, db: Database):
    await db.delete(await require_project(db, project_id, lock=True))


@router.get("/{project_id}")
async def get_project(project_id: uuid.UUID, db: Database):
    project = await require_project(db, project_id)
    documents = await projects.project_documents(db, project_id)
    return {**project_response(project), "documents": [document_to_dict(doc) for doc in documents]}


@router.get("/{project_id}/conversations")
async def list_project_conversations(
    project_id: uuid.UUID,
    db: Database,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    await require_project(db, project_id)
    rows = list(
        await db.scalars(
            select(Conversation)
            .where(Conversation.project_id == project_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id)
            .limit(51)
            .offset(offset)
        )
    )
    return {
        "conversations": [await conversations.conversation_to_dict(row) for row in rows[:50]],
        "more": len(rows) > 50,
    }


@router.put("/{project_id}/documents/{document_id}", status_code=204)
async def link_document(project_id: uuid.UUID, document_id: uuid.UUID, db: Database):
    await require_project(db, project_id, lock=True)
    if await db.get(ProjectDocument, (project_id, document_id)):
        return
    document = await db.scalar(
        select(Document)
        .where(
            Document.id == document_id,
            projects.shareable_document(),
        )
        .with_for_update()
    )
    if document is None:
        raise HTTPException(404, "Choose a shared document from Workspace.")
    if document.digestion_status != "ready":
        raise HTTPException(409, "Index this document in Workspace before adding it.")
    db.add(ProjectDocument(project_id=project_id, document_id=document_id))


@router.delete("/{project_id}/documents/{document_id}", status_code=204)
async def unlink_document(project_id: uuid.UUID, document_id: uuid.UUID, db: Database):
    await require_project(db, project_id, lock=True)
    link = await db.get(ProjectDocument, (project_id, document_id))
    if link is not None:
        await db.delete(link)

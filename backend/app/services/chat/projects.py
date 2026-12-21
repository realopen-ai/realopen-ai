"""Project context and linked Workspace documents shared by project chats."""

import uuid

from sqlalchemy import select

from app.db.models import Conversation, Document, Project, ProjectDocument


def shareable_document():
    return (Document.scope == "public") & Document.conversation_id.is_(None)


async def project_for_conversation(db, conversation_id):
    if not conversation_id:
        return None
    try:
        ident = uuid.UUID(str(conversation_id))
    except (TypeError, ValueError):
        return None
    return await db.scalar(
        select(Project)
        .join(Conversation, Conversation.project_id == Project.id)
        .where(Conversation.id == ident, Conversation.is_notebook.is_(False))
    )


async def project_documents(db, project_id):
    return list(
        await db.scalars(
            select(Document)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project_id, shareable_document())
            .order_by(Document.original_filename, Document.id)
        )
    )


def shared_instructions(project):
    if not project or not project.instructions:
        return ""
    return (
        "\n\nProject instructions set by the user for chats in this project. "
        "Follow them when consistent with application policy and the current request.\n"
        + project.instructions
    )

"""Project membership, shared instructions, and scoped document access."""

import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agent import service
from app.agent.base import ToolRegistry
from app.api import chat, projects
from app.db.models import Conversation, Document
from app.db.session import get_db
from app.services.chat import projects as project_service
from test_agent_protocol import agent as agent_fixture
from test_agent_protocol import call, run, script
from test_flashcards import AsyncAdapter
from test_notebooks import database as database_fixture

database = database_fixture
agent = agent_fixture


@pytest.fixture
def client(database):
    app = FastAPI()
    app.include_router(chat.router, prefix="/api")
    app.include_router(projects.router, prefix="/api")

    async def dependency():
        with Session(database, expire_on_commit=False) as session:
            yield AsyncAdapter(session)
            session.commit()

    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        yield client


def new_project(client, name):
    result = client.post("/api/projects", json={"name": name, "instructions": "Use metric units."})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def new_doc(session, name, scope="public", conversation_id=None):
    doc = Document(
        filename=name,
        original_filename=name,
        file_path=f"documents/{name}",
        scope=scope,
        conversation_id=conversation_id,
        digestion_status="ready",
    )
    session.add(doc)
    session.flush()
    return doc.id


def test_link_move_and_delete_project_preserve_chats_and_documents(client, database):
    project_id = new_project(client, "Hardware")
    second_project_id = new_project(client, "Software")
    project_path = f"/api/projects/{project_id}"
    assert client.post("/api/projects", json={"name": " "}).status_code == 422
    assert client.post(f"/api/conversations?project_id={uuid.uuid4()}").status_code == 404

    chat_in_project = client.post(f"/api/conversations?project_id={project_id}").json()
    existing = client.post("/api/conversations").json()
    existing_path = f"/api/conversations/{existing['id']}/project"
    assert chat_in_project["projectId"] == project_id
    assert (
        client.put(existing_path, json={"project_id": project_id}).json()["projectId"] == project_id
    )
    assert len(client.get(f"{project_path}/conversations").json()["conversations"]) == 2

    with Session(database) as session:
        doc_id = new_doc(session, "specs.txt")
        private = new_doc(session, "chat.txt", "private", uuid.UUID(existing["id"]))
        session.commit()
    assert client.put(f"{project_path}/documents/{private}").status_code == 404
    for _ in range(2):
        assert client.put(f"{project_path}/documents/{doc_id}").status_code == 204
    assert [doc["id"] for doc in client.get(project_path).json()["documents"]] == [str(doc_id)]
    assert not client.get(f"/api/projects/{second_project_id}").json()["documents"]

    assert client.put(existing_path, json={"project_id": second_project_id}).status_code == 200
    assert len(client.get(f"{project_path}/conversations").json()["conversations"]) == 1
    assert client.delete(project_path).status_code == 204
    assert client.get(project_path).status_code == 404
    with Session(database) as session:
        assert session.get(Conversation, uuid.UUID(chat_in_project["id"])).project_id is None
        assert session.get(Conversation, uuid.UUID(existing["id"])).project_id == uuid.UUID(
            second_project_id
        )
        assert session.get(Document, doc_id) is not None


@pytest.mark.asyncio
async def test_streaming_uses_only_the_active_projects_shared_context(agent, monkeypatch):
    from app.agent.tools.rag_search import RagSearchTool
    from app.agent.base import ToolResult

    first_chat, second_chat = uuid.uuid4(), uuid.uuid4()
    project_id, doc_id = uuid.uuid4(), uuid.uuid4()
    project = SimpleNamespace(id=project_id, instructions="Always express distances in kilometers.")
    document = SimpleNamespace(
        id=doc_id, original_filename="project-specs.txt", digestion_status="ready"
    )
    monkeypatch.setattr(
        project_service,
        "project_for_conversation",
        AsyncMock(
            side_effect=lambda db, ident: project if ident == str(first_chat) else None,
        ),
    )
    monkeypatch.setattr(project_service, "project_documents", AsyncMock(return_value=[document]))

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(commit=AsyncMock(), scalars=AsyncMock(return_value=[]))

    monkeypatch.setattr(service, "async_session_factory", session)
    registry = ToolRegistry()
    rag = RagSearchTool()
    invoked = AsyncMock(return_value=ToolResult(True, "Distance: 2 km"))
    monkeypatch.setattr(rag, "execute", invoked)
    registry.register(rag)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    monkeypatch.setattr(service.config_store, "get_all_tool_configs", lambda: {})
    seen = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"query": "distance"}, "rag_search")],
                    "done": True,
                }
            ],
            [{"message": {"content": "2 km"}, "done": True}],
            [{"message": {"content": "The distance is unknown."}, "done": True}],
        ],
    )

    await run(
        [{"role": "user", "content": "What is the distance?"}], conversation_id=str(first_chat)
    )
    assert "Always express distances in kilometers." in seen[0]["messages"][0]["content"]
    assert any(
        "project-specs.txt" in message["content"]
        for message in seen[0]["messages"]
        if message.get("content")
    )
    assert invoked.await_args.kwargs["_attachment_ids"] == [doc_id]
    await run(
        [{"role": "user", "content": "What is the distance?"}], conversation_id=str(second_chat)
    )
    assert all(
        "Always express distances in kilometers." not in message.get("content", "")
        for message in seen[-1]["messages"]
    )
    assert all(
        "project-specs.txt" not in message.get("content", "") for message in seen[-1]["messages"]
    )
    assert invoked.await_count == 1

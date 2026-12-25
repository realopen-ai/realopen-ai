"""Global Search returns distinct, navigable groups from local records."""

from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import global_search
from app.db.models import Artifact, Conversation, Document, Project, StudyNote
from app.db.session import get_db
from test_flashcards import AsyncAdapter
from test_notebooks import database as workspace_database

database = workspace_database


def test_search_combines_chat_titles_messages_and_workspace_items(database, monkeypatch):
    with Session(database) as session:
        project = Project(name="Atlas project")
        session.add(project)
        session.flush()
        titled = Conversation(title="Atlas planning", project_id=project.id)
        by_message = Conversation(title="Travel")
        session.add_all([titled, by_message])
        document = Document(
            filename="Renamed.txt",
            original_filename="Atlas 100%.txt",
            file_path="workspace/source.txt",
        )
        session.add(document)
        session.flush()
        session.add_all(
            [
                Artifact(title="Atlas report", kind="report"),
                Artifact(title="Atlas upload", kind="upload", document_id=document.id),
                StudyNote(title="Atlas notes"),
                StudyNote(title="Geography", content="Sand. " * 200 + "The Atlas is 2,500 km long."),
                StudyNote(title="Cooking", content="Tagine"),
            ]
        )
        titled_id, by_message_id = str(titled.id), str(by_message.id)
        session.commit()

    match = AsyncMock(
        return_value=[
            {"conversation_id": titled_id, "content_snippet": "Atlas meeting agenda"},
            {"conversation_id": by_message_id, "content_snippet": "Trip to Atlas"},
        ]
    )
    monkeypatch.setattr(global_search, "search_past_messages", match)
    app = FastAPI()
    app.include_router(global_search.router, prefix="/api")

    async def dependency():
        with Session(database) as session:
            yield AsyncAdapter(session)

    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        response = client.get("/api/search", params={"q": "atlas"})
        assert response.status_code == 200, response.text
        groups = response.json()["groups"]
        assert [chat["id"] for chat in groups["chats"]] == [titled_id, by_message_id]
        assert groups["chats"][0]["project_name"] == "Atlas project"
        assert groups["chats"][1]["snippet"] == "Trip to Atlas"
        assert [item["title"] for item in groups["documents"]] == ["Renamed.txt"]
        assert [item["title"] for item in groups["artifacts"]] == ["Atlas report"]
        assert [item["title"] for item in groups["notes"]] == ["Atlas notes", "Geography"]
        assert groups["notes"][0]["snippet"] is None
        assert "The Atlas is 2,500 km long." in groups["notes"][1]["snippet"]
        assert len(groups["notes"][1]["snippet"]) < 300
        assert [item["title"] for item in groups["projects"]] == ["Atlas project"]
        assert match.await_args.kwargs["one_per_conversation"] is True

        response = client.get("/api/search", params={"q": "%", "kind": "documents"})
        assert list(response.json()["groups"]) == ["documents"]
        assert len(response.json()["groups"]["documents"]) == 1
        match.assert_awaited_once()
        assert client.get("/api/search", params={"q": " "}).json() == {"groups": {}}
        assert (
            client.get("/api/search", params={"q": "atlas", "kind": "invalid"}).status_code == 422
        )

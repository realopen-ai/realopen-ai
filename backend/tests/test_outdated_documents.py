"""Documents read by an older version can be indexed again in the background."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api import documents as api
from app.db.models import Document
from app.services.retrieval import embeddings, rag


def _document(name="a.pdf", version=None, status="ready", error=None):
    return Document(
        id=uuid.uuid4(),
        filename=name,
        digestion_status=status,
        digestion_error=error,
        reading_version=version,
    )


@pytest.mark.parametrize(
    "document,outdated",
    [
        (_document(), True),
        (_document("a.DOCX"), True),
        (_document("notes.md", version=1), True),
        (_document("notes.md", version=2), False),
        (_document("a.xlsx", version=2), True),
        (_document("a.xlsx", version=3), False),
        (_document(version=rag.READING_VERSION), False),
        (_document("a.txt"), False),
        (_document("a.xls"), False),
        (_document(status="failed"), False),
        (_document(error=rag.IMPROVING), False),
        (_document(error=rag.NOT_SEARCHABLE), False),
    ],
)
def test_only_older_documents_that_gain_are_offered(document, outdated):
    assert rag.is_outdated(document) is outdated


@pytest.mark.asyncio
async def test_they_are_marked_before_the_work_starts(monkeypatch):
    old, new, text = _document(), _document(version=rag.READING_VERSION), _document("a.txt")
    db = MagicMock(commit=AsyncMock())
    db.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [old, new, text]))
    started = []

    def start(doc_id):
        db.commit.assert_awaited_once()  # a restart must find the mark
        started.append(doc_id)

    monkeypatch.setattr(rag, "improve_in_background", start)
    assert await rag.reindex_outdated(db) == 1
    assert started == [old.id]
    assert [doc.digestion_error for doc in (old, new, text)] == [rag.IMPROVING, None, None]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,given_up", [(ValueError("file missing"), True), (RuntimeError("model off"), False)]
)
async def test_a_failure_leaves_the_document_as_it_was(monkeypatch, error, given_up):
    document = _document(error=rag.IMPROVING)
    saved = []

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def execute(self, statement):
            saved.append(statement.compile().params)

        commit = AsyncMock()

    monkeypatch.setattr(rag, "async_session_factory", Session)
    monkeypatch.setattr(rag, "get_document", AsyncMock(return_value=document))
    monkeypatch.setattr(rag, "reindex_document", AsyncMock(side_effect=error))
    await rag._improve(document.id)
    assert saved[0]["digestion_error"] is None
    assert [p["reading_version"] for p in saved[1:]] == [rag.READING_VERSION] * given_up


@pytest.mark.asyncio
async def test_nothing_starts_without_the_embedding_model(monkeypatch):
    start = AsyncMock()
    monkeypatch.setattr(rag, "get_embedding", AsyncMock(return_value=None))
    monkeypatch.setattr(rag, "reindex_outdated", start)
    with pytest.raises(HTTPException) as refused:
        await api.reindex_outdated_documents()
    assert refused.value.status_code == 503
    assert refused.value.detail == api.MODEL_OFF
    start.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_model_started_just_now_is_noticed(monkeypatch):
    asked = []

    async def embed(text):
        asked.append(text)
        return [0.1] if not embeddings._ollama_embed_down else None

    monkeypatch.setattr(embeddings, "_ollama_embed_down", True)
    monkeypatch.setattr(rag, "get_embedding", embed)
    monkeypatch.setattr(rag, "reindex_outdated", AsyncMock(return_value=2))
    monkeypatch.setattr(api, "async_session_factory", MagicMock(return_value=AsyncMock()))
    assert await api.reindex_outdated_documents() == {"started": 2}
    await api.reindex_outdated_documents()
    assert asked[0] != asked[1]  # a remembered answer proves nothing

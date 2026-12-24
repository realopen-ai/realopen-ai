"""Indexing a document again keeps its old index until the new one is complete."""

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.sql import Delete, Update

from app.services.retrieval import rag


class _Session:
    """Records what is saved, session by session."""

    def __init__(self, sessions, counts):
        self.sessions, self.counts = sessions, counts
        self.deleted, self.added, self.values, self.committed = False, [], {}, False
        sessions.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def add_all(self, rows):
        self.added += rows

    async def commit(self):
        self.committed = True

    async def rollback(self):
        pass

    async def execute(self, statement):
        if isinstance(statement, Delete):
            self.deleted = True
        if isinstance(statement, Update):
            self.values = statement.compile().params
        return SimpleNamespace(
            one=lambda: self.counts,
            first=lambda: ("documents/x/a.txt",),
            scalar_one_or_none=lambda: SimpleNamespace(id=uuid.uuid4()),
        )


@pytest.fixture
def reindex(monkeypatch, tmp_path):
    async def run(embedding, counts):
        """Index a small file again; returns the sessions and the error."""
        sessions: list = []

        async def embed(texts):
            return [embedding for _ in texts]

        monkeypatch.setattr(rag, "get_embeddings", embed)
        monkeypatch.setattr(rag, "get_document_dir", lambda doc_id: tmp_path)
        monkeypatch.setattr(rag, "async_session_factory", lambda: _Session(sessions, counts))
        error = None
        try:
            await rag.digest_document(
                _Session(sessions, counts),
                file_bytes=b"Some words to search.",
                filename="a.txt",
                scope="public",
                reuse_doc_id=uuid.uuid4(),
            )
        except RuntimeError as caught:
            error = caught
        return sessions, error

    return run


@pytest.mark.asyncio
async def test_the_old_index_stays_when_the_model_is_off(reindex):
    sessions, error = await reindex(None, (5, 0))
    assert "previous index was kept" in str(error)
    assert not any(session.deleted or session.added for session in sessions)
    assert sessions[-1].values["digestion_status"] == "ready"
    assert not any(s.values.get("digestion_status") == "digesting" for s in sessions)


@pytest.mark.asyncio
async def test_old_and_new_chunks_change_places_in_one_transaction(reindex):
    sessions, error = await reindex([0.1] * 768, (5, 0))
    assert error is None
    (swap,) = [session for session in sessions if session.deleted or session.added]
    assert swap.deleted and swap.committed and len(swap.added) == 1
    assert next(s.values for s in reversed(sessions) if s.values)["digestion_error"] is None


@pytest.mark.asyncio
async def test_a_document_without_an_index_is_saved_without_the_model(reindex):
    sessions, error = await reindex(None, (0, 0))
    assert error is None
    assert sessions[0].values["digestion_status"] == "digesting"
    assert sum(len(session.added) for session in sessions) == 1
    assert {"digestion_status": "ready", "digestion_error": rag.NOT_SEARCHABLE}.items() <= (
        next(s.values for s in reversed(sessions) if s.values).items()
    )

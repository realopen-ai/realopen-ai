"""Documents saved without embeddings are marked, and finished when added again."""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk
from app.services.retrieval import rag
from test_flashcards import AsyncAdapter

OLD = datetime(2025, 1, 1)


def _document(name, status="ready", error=None):
    return Document(
        id=uuid.uuid4(),
        filename=name,
        original_filename=name,
        mime_type="text/plain",
        file_path=name,
        file_size_bytes=1,
        content_hash=name,
        scope="public",
        digestion_status=status,
        digestion_error=error,
        updated_at=OLD,
    )


@pytest.mark.asyncio
async def test_old_documents_without_embeddings_are_marked(monkeypatch):
    engine = create_engine("sqlite://")
    Document.metadata.create_all(
        engine, tables=[Document.__table__, DocumentChunk.__table__]
    )
    # name: (chunks, chunks without an embedding, status, error)
    cases = {
        "complete": (20, 0, "ready", None),
        "few missing": (20, 2, "ready", None),
        "some missing": (20, 3, "ready", None),
        "all missing": (1, 1, "ready", None),
        "no chunks": (0, 0, "ready", None),
        "failed": (2, 2, "failed", "reason"),
    }
    with Session(engine) as session:
        for name, (total, missing, status, error) in cases.items():
            document = _document(name, status, error)
            session.add(document)
            session.flush()
            for index in range(total):
                session.add(
                    DocumentChunk(
                        document_id=document.id,
                        chunk_index=index,
                        text="words",
                        chunk_type="text",
                        embedding=None if index < missing else [0.1] * 768,
                    )
                )
        session.commit()

        @asynccontextmanager
        async def factory():
            yield AsyncAdapter(session)

        monkeypatch.setattr(rag, "async_session_factory", factory)
        await rag.flag_unsearchable_documents()
        session.expire_all()
        documents = session.query(Document).all()
        found = {d.filename: d.digestion_error for d in documents}
        assert {d.updated_at for d in documents} == {OLD}
    assert found == {
        "complete": None,
        "few missing": None,
        "some missing": rag.NOT_SEARCHABLE,
        "all missing": rag.NOT_SEARCHABLE,
        "no chunks": None,
        "failed": "reason",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [None, rag.NOT_SEARCHABLE])
async def test_adding_a_file_again_finishes_its_index(monkeypatch, error):
    existing = _document("a.txt", error=error)
    existing.total_chunks = existing.total_images = 0
    reused = []

    class Db:
        async def execute(self, _):
            return SimpleNamespace(scalar_one_or_none=lambda: existing)

    digest = rag.digest_document

    async def again(db, **kwargs):
        reused.append(kwargs["reuse_doc_id"])
        return existing

    monkeypatch.setattr(rag, "digest_document", again)
    result = await digest(
        Db(), file_bytes=b"words", filename="a.txt", scope="public"
    )
    assert result is existing
    assert reused == ([existing.id] if error else [])

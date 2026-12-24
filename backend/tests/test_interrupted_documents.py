"""A document cut off by a restart must not stay "indexing" forever."""

from contextlib import asynccontextmanager

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Document
from app.services.retrieval import rag
from test_flashcards import AsyncAdapter


@pytest.mark.asyncio
async def test_restart_frees_documents_that_were_being_processed(monkeypatch):
    engine = create_engine("sqlite://")
    Document.metadata.create_all(engine, tables=[Document.__table__])
    states = ["digesting", "ready", "failed", "not_indexed"]
    with Session(engine) as session:
        for state in states:
            session.add(
                Document(
                    filename=state,
                    original_filename=state,
                    mime_type="text/plain",
                    file_path=state,
                    file_size_bytes=1,
                    content_hash=state,
                    scope="public",
                    digestion_status=state,
                    digestion_error="old reason" if state == "failed" else None,
                )
            )
        session.commit()

        @asynccontextmanager
        async def factory():
            yield AsyncAdapter(session)

        monkeypatch.setattr(rag, "async_session_factory", factory)
        await rag.recover_interrupted_documents()

        session.expire_all()
        found = {
            doc.filename: (doc.digestion_status, doc.digestion_error)
            for doc in session.query(Document)
        }
    assert found == {
        "digesting": ("failed", rag.INTERRUPTED),
        "ready": ("ready", None),
        "failed": ("failed", "old reason"),
        "not_indexed": ("not_indexed", None),
    }

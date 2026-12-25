"""Another embedding model takes over when all its vectors are ready, not before."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import AppState, Base, Conversation, Document, DocumentChunk, Memory
from app.services.memory.relevance import relevant_context
from app.services.retrieval import embeddings, rag, reembedding
from test_flashcards import AsyncAdapter
from test_unsearchable_documents import _document

OLD, NEW = reembedding.FIRST_MODEL, "embeddinggemma:300m"
DAY = datetime(2025, 1, 1)


@pytest.fixture
def library(monkeypatch):
    engine = create_engine("sqlite://")
    tables = [m.__table__ for m in (AppState, Conversation, Document, DocumentChunk, Memory)]
    Base.metadata.create_all(engine, tables=tables)
    installed, asked = [OLD, NEW], []

    async def tags(force=False):
        return [{"id": name} for name in installed]

    async def embed(model, texts):
        asked.append((model, texts))
        return [[2.0] * 768 for _ in texts]

    with Session(engine) as session:

        @asynccontextmanager
        async def factory():
            yield AsyncAdapter(session)

        session.installed, session.asked = installed, asked
        monkeypatch.setattr(reembedding, "async_session_factory", factory)
        monkeypatch.setattr(reembedding.providers, "_fetch_ollama_tags", tags)
        monkeypatch.setattr(embeddings, "embed_with", embed)
        monkeypatch.setattr(reembedding, "_LOCK", "SELECT 1")
        monkeypatch.setattr(reembedding, "_BATCH", 2)
        monkeypatch.setattr(reembedding, "_RETRY_SECONDS", 0.01)
        monkeypatch.setattr(reembedding, "_task", None)
        monkeypatch.setattr(type(reembedding.settings), "resolve_model", lambda *args: NEW)
        monkeypatch.setattr(embeddings, "_resolved_model", OLD)
        monkeypatch.setattr(embeddings, "_ollama_url", "http://ollama")
        yield session


def _fill(session):
    document = _document("book", error=rag.NOT_SEARCHABLE)
    session.add(document)
    session.flush()
    for index in range(5):
        vector = [1.0] * 768 if index else None
        session.add(
            DocumentChunk(
                document_id=document.id, chunk_index=index, text=f"part {index}", embedding=vector
            )
        )
    session.add(Memory(text="Likes tea", embedding=[1.0] * 768, updated_at=DAY))
    session.add(
        Conversation(title="t", summary="A trip", summary_embedding=[1.0] * 768, updated_at=DAY)
    )
    session.add(Conversation(title="no summary", updated_at=DAY))
    session.commit()


def _vectors(session):
    session.expire_all()
    found = [row.embedding for row in session.query(DocumentChunk).order_by("chunk_index")]
    found += [row.embedding for row in session.query(Memory)]
    found += [row.summary_embedding for row in session.query(Conversation).order_by("title")]
    return [None if vector is None else float(vector[0]) for vector in found]


@pytest.mark.asyncio
async def test_all_vectors_change_at_once(library):
    _fill(library)
    library.installed.remove(NEW)
    await reembedding.start()
    await asyncio.sleep(0.05)
    before = [None, *[1.0] * 5, None, 1.0]
    assert _vectors(library) == before and embeddings.get_embedding_model() == OLD
    assert not library.asked  # the model is not installed yet

    await reembedding.hold()  # a document is being saved
    library.installed.append(NEW)
    await asyncio.sleep(0.1)
    assert sum(len(texts) for _, texts in library.asked) == 7
    assert _vectors(library) == before and embeddings.get_embedding_model() == OLD

    reembedding.release()
    await reembedding._task
    assert _vectors(library) == [2.0] * 6 + [None, 2.0]
    assert embeddings.get_embedding_model() == NEW
    assert library.get(AppState, reembedding.STATE).value == NEW
    assert library.query(Document).one().digestion_error is None
    # Nothing changed for the user.
    assert {row.updated_at for row in library.query(Conversation)} == {DAY}
    assert library.query(Memory).one().updated_at == DAY


@pytest.mark.asyncio
async def test_work_goes_on_after_a_restart(library):
    _fill(library)
    for row in library.query(DocumentChunk).limit(4):
        row.embedding_next = [2.0] * 768
    library.commit()
    await reembedding.start()
    await reembedding._task
    assert sum(len(texts) for _, texts in library.asked) == 3


@pytest.mark.asyncio
async def test_a_new_library_starts_with_the_chosen_model(library):
    await reembedding.start()
    assert embeddings.get_embedding_model() == NEW and reembedding._task is None


@pytest.mark.asyncio
async def test_a_new_library_does_not_wait_for_a_download(library):
    library.installed.remove(NEW)
    await reembedding.start()
    assert embeddings.get_embedding_model() == OLD
    library.installed.append(NEW)
    await reembedding._task
    assert embeddings.get_embedding_model() == NEW


@pytest.mark.asyncio
async def test_one_refused_text_does_not_stop_the_others(library, monkeypatch):
    _fill(library)

    async def embed(model, texts):
        if "part 3" in texts:
            raise httpx.HTTPError("too long")
        return [[2.0] * 768 for _ in texts]

    monkeypatch.setattr(embeddings, "embed_with", embed)
    await reembedding.start()
    await reembedding._task
    assert _vectors(library) == [2.0, 2.0, 2.0, None, 2.0, 2.0, None, 2.0]


@pytest.mark.asyncio
async def test_a_model_with_other_vectors_changes_nothing(library, monkeypatch):
    _fill(library)

    async def embed(model, texts):
        return [[2.0] * 1024 for _ in texts]

    monkeypatch.setattr(embeddings, "embed_with", embed)
    await reembedding.start()
    await reembedding._task
    assert embeddings.get_embedding_model() == OLD
    assert _vectors(library) == [None, *[1.0] * 5, None, 1.0]


def test_a_changed_text_forgets_its_next_vector():
    memory = Memory(text="Likes tea", embedding_next=[1.0] * 768)
    memory.text = "Likes coffee"
    chat = Conversation(summary="A", summary_embedding_next=[1.0] * 768)
    chat.summary = "B"
    assert memory.embedding_next is None and chat.summary_embedding_next is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "saved", "asked"),
    [(OLD, "tea", "tea"), (NEW, "title: none | text: tea", "task: search result | query: tea")],
)
async def test_texts_and_questions_are_told_apart(monkeypatch, model, saved, asked):
    sent = []

    async def post(self, url, json):
        sent.append(json["prompt"])
        return httpx.Response(200, json={"embedding": [1.0]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(embeddings, "_ollama_url", "http://ollama")
    monkeypatch.setattr(embeddings, "_resolved_model", OLD)
    monkeypatch.setattr(embeddings, "_ollama_embed_down", False)
    embeddings.use_model(model)
    embeddings.clear_embedding_cache()
    await embeddings.get_embedding("tea")
    await embeddings.get_embedding("tea", question=True)
    assert sent == ([saved] if saved == asked else [saved, asked])
    embeddings.clear_embedding_cache()


@pytest.mark.parametrize(("model", "score", "kept"), [(OLD, 0.5, False), (NEW, 0.5, True)])
def test_a_close_memory_without_common_words_counts(monkeypatch, model, score, kept):
    monkeypatch.setattr(embeddings, "_resolved_model", model)
    monkeypatch.setattr(embeddings, "_ollama_url", "http://ollama")
    assert relevant_context("snack for my flight", "Allergic to peanuts", score) is kept

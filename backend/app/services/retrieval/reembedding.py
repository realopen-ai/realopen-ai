"""Change the embedding model without losing the search.

Vectors of two models cannot be compared. The saved ones therefore stay in use,
with the model that made them, while those of the new model are prepared next to
them. When all are ready, they change places in one transaction. The work goes
on after a restart, and waits for a model that is not installed yet.
"""

import asyncio
import logging
from typing import Optional

from sqlalchemy import func, select, text, update

from app.config import settings
from app.db.models import AppState, Conversation, Document, DocumentChunk, Memory
from app.db.session import async_session_factory
from app.services.inference import providers
from app.services.retrieval import embeddings

logger = logging.getLogger(__name__)

STATE = "embedding.model"
# What every vector was made with before the model was written down.
FIRST_MODEL = "nomic-embed-text:v1.5"
DIMENSIONS = 768
_BATCH = 16
_RETRY_SECONDS = 60
# Reading goes on, saving waits until the vectors have changed places.
_LOCK = "LOCK TABLE document_chunks, memories, conversations IN SHARE ROW EXCLUSIVE MODE"

# The text, the vector in use and the next one of everything that is searched.
_PLACES = (
    (DocumentChunk, DocumentChunk.text, DocumentChunk.embedding, DocumentChunk.embedding_next),
    (Memory, Memory.text, Memory.embedding, Memory.embedding_next),
    (
        Conversation,
        Conversation.summary,
        Conversation.summary_embedding,
        Conversation.summary_embedding_next,
    ),
)

_task: Optional[asyncio.Task] = None
_saving = 0
_swapping = asyncio.Lock()


async def hold() -> None:
    """Keep the model until `release`, from making vectors to saving them."""
    global _saving
    async with _swapping:
        _saving += 1


def release() -> None:
    global _saving
    _saving -= 1


async def _installed(model: str) -> bool:
    names = {item["id"] for item in await providers._fetch_ollama_tags()}
    return model in names or f"{model}:latest" in names


async def start() -> None:
    """Use the model of the saved vectors, and move to the chosen one if it differs."""
    global _task
    wanted = settings.resolve_model(settings.MEMORY_EMBEDDING_MODEL_ROLE)
    async with async_session_factory() as db:
        current = await db.scalar(select(AppState.value).where(AppState.key == STATE))
        if current is None:
            used = False
            for _, _, vector, _ in _PLACES:
                used = used or bool(await db.scalar(select(func.count()).where(vector.isnot(None))))
            wait = not used and not await _installed(wanted) and await _installed(FIRST_MODEL)
            current = FIRST_MODEL if used or wait else wanted
            db.add(AppState(key=STATE, value=current))
            await db.commit()
    embeddings.use_model(current)
    if current != wanted:
        logger.info("Preparing the search for %s; %s stays in use until then", wanted, current)
        _task = asyncio.create_task(_change(wanted))


async def stop() -> None:
    if _task is not None:
        _task.cancel()
        await asyncio.gather(_task, return_exceptions=True)


async def _change(model: str) -> None:
    refused: set = set()  # texts the model gives no vector for
    while True:
        try:
            if await _installed(model):
                if await _prepare(model, refused):
                    continue
                if await _swap(model, refused):
                    logger.info("The search now uses %s", model)
                    return
        except asyncio.CancelledError:
            raise
        except _Unusable as error:
            logger.warning("%s cannot be used for the search: %s", model, error)
            return
        except Exception as error:
            logger.info("Preparing the search for %s waits: %s", model, error)
        await asyncio.sleep(_RETRY_SECONDS)


class _Unusable(Exception):
    pass


def _missing(place, refused):
    model, content, _, following = place
    query = select(model.id, content).where(
        content.isnot(None), func.trim(content) != "", following.is_(None)
    )
    return query.where(model.id.notin_(refused)) if refused else query


async def _prepare(model: str, refused: set) -> bool:
    """Make the next vectors of some texts. False when there are none left."""
    for place in _PLACES:
        table, content, _, following = place
        async with async_session_factory() as db:
            rows = (await db.execute(_missing(place, refused).limit(_BATCH))).all()
        if not rows:
            continue
        try:
            vectors = await embeddings.embed_with(model, [row[1] for row in rows])
        except Exception:
            if len(rows) == 1:
                raise
            # One text may stop the others.
            vectors = []
            for row in rows:
                try:
                    vectors += await embeddings.embed_with(model, [row[1]])
                except Exception:
                    vectors.append(None)
            if not any(vectors):
                raise
        async with async_session_factory() as db:
            for row, vector in zip(rows, vectors, strict=True):
                if not vector:
                    refused.add(row[0])
                    continue
                if len(vector) != DIMENSIONS:
                    raise _Unusable(f"its vectors have {len(vector)} numbers, not {DIMENSIONS}")
                # A text that changed meanwhile gets its vector in the next round.
                await db.execute(
                    update(table)
                    .where(table.id == row[0], content == row[1])
                    .values({following: vector, **_unchanged(table)})
                    .execution_options(synchronize_session=False)
                )
            await db.commit()
        return True
    return False


def _unchanged(table) -> dict:
    """Nothing changed for the user: keep the date."""
    return {table.updated_at: table.updated_at} if hasattr(table, "updated_at") else {}


async def _swap(model: str, refused: set) -> bool:
    """Put the next vectors in use. False when some are missing again."""
    async with _swapping:
        while _saving:
            await asyncio.sleep(0.2)
        async with async_session_factory() as db:
            await db.execute(text(_LOCK))
            for place in _PLACES:
                if (await db.execute(_missing(place, refused).limit(1))).first():
                    return False
            for table, _, vector, following in _PLACES:
                await db.execute(
                    update(table)
                    .where((vector.isnot(None)) | (following.isnot(None)))
                    .values({vector: following, following: None, **_unchanged(table)})
                    .execution_options(synchronize_session=False)
                )
            # Texts saved while the old model did not answer are searchable now.
            from app.services.retrieval.rag import NOT_SEARCHABLE

            await db.execute(
                update(Document)
                .where(Document.digestion_error == NOT_SEARCHABLE)
                .values(digestion_error=None, updated_at=Document.updated_at)
                .execution_options(synchronize_session=False)
            )
            await db.execute(update(AppState).where(AppState.key == STATE).values(value=model))
            await db.commit()
        embeddings.use_model(model)
    return True

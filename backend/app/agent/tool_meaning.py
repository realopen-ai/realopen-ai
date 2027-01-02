"""Chooses the tools to offer by what a message means, not by the words in it.

This is only a head start for the first step. A request may need any number of
tools: the agent calls the others by name when it reaches them, and the application
loads them. For needs that no name fits, discover_tools takes a description
(``find``).

Each tool has example requests (tool_examples). The embedding model, which also
finds documents and memories, turns them and the message into vectors, and the
tools with the closest examples are offered. This works in the languages of that
model, without a list of keywords for each.

Everything that can go wrong leads back to the keywords of ``routing``: ``choose``
then returns None. Links, names of tools and the user's own keywords keep their
exact rules there.
"""

import asyncio
import hashlib
import logging
from pathlib import Path

import numpy as np

from app.agent import routing
from app.agent.tool_examples import EXAMPLES, NO_TOOL
from app.config import settings
from app.services.retrieval import embeddings

logger = logging.getLogger(__name__)

# Measured with EmbeddingGemma. A tool counts by its closest examples; it may be a
# little further away than small talk, but not much further than the best tool.
_CLOSEST = 3
_BEHIND_SMALL_TALK = 0.04
_BEHIND_BEST = 0.15
# Loading the model takes about a second. Longer than this, the keywords decide.
_TIMEOUT_SECONDS = 4.0
_BATCH = 32
# A long message is mostly pasted text; what is asked stands at its start or end.
_MAX_WORDS, _MAX_CHARACTERS = 80, 1200
# "Yes, do it" says nothing without the message before.
_SHORT_CHARACTERS = 25

_names = [None] * len(NO_TOOL) + [name for name, texts in EXAMPLES.items() for _ in texts]
_texts = [*NO_TOOL, *(text for texts in EXAMPLES.values() for text in texts)]
_ready: tuple[str, np.ndarray] | None = None
_task: asyncio.Task | None = None


def _unit(vectors) -> np.ndarray:
    matrix = np.asarray(vectors, dtype=np.float32)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)


def _file(model: str) -> Path:
    key = hashlib.sha256("\n".join([model, *_texts]).encode()).hexdigest()[:24]
    return settings.get_data_dir() / "cache" / "tool-examples" / f"{key}.npy"


def _load(path: Path) -> np.ndarray | None:
    try:
        saved = np.load(path, allow_pickle=False)
    except (OSError, ValueError, EOFError):
        return None
    return _unit(saved) if saved.ndim == 2 and len(saved) == len(_texts) else None


def _save(path: Path, matrix: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    with partial.open("wb") as file:
        np.save(file, matrix.astype(np.float16))
    partial.replace(path)
    for other in path.parent.glob("*.npy"):
        if other != path:
            other.unlink(missing_ok=True)


async def _prepare(model: str) -> None:
    global _ready
    try:
        path = _file(model)
        matrix = await asyncio.to_thread(_load, path)
        if matrix is None:
            vectors = []
            for start in range(0, len(_texts), _BATCH):
                part = await embeddings.embed_questions(_texts[start : start + _BATCH])
                if part is None:
                    return  # tried again with a later message
                vectors += part
            matrix = _unit(vectors)
            try:
                await asyncio.to_thread(_save, path, matrix)
            except OSError as error:
                logger.warning("Tool examples could not be saved: %s", error)
        _ready = (model, matrix)
    except Exception:
        logger.exception("Tool examples could not be prepared")


def _examples(model: str) -> np.ndarray | None:
    """The vectors of the examples, or None while they are made in the background."""
    global _task
    if _ready and _ready[0] == model:
        return _ready[1]
    if _task is None or _task.done():
        _task = asyncio.create_task(_prepare(model))
    return None


def is_short(message: str) -> bool:
    return 0 < len(message.strip()) <= _SHORT_CHARACTERS


def _shortened(message: str) -> str:
    if len(message) > _MAX_CHARACTERS:
        half = _MAX_CHARACTERS // 2
        message = f"{message[:half]} {message[-half:]}"
    words = message.split()
    if len(words) > _MAX_WORDS:
        words = words[: _MAX_WORDS // 2] + words[-_MAX_WORDS // 2 :]
    return " ".join(words)


def _closest(vector, examples, names: set[str], owners=_names) -> list[str]:
    """Tools for one text, best first."""
    near: dict[str | None, list[float]] = {}
    for name, value in zip(owners, examples @ vector):
        if name is None or name in names:
            near.setdefault(name, []).append(float(value))
    scores = {
        name: sum(sorted(values)[-_CLOSEST:]) / min(len(values), _CLOSEST)
        for name, values in near.items()
    }
    small_talk = scores.pop(None)
    if not scores:
        return []
    least = max(small_talk - _BEHIND_SMALL_TALK, max(scores.values()) - _BEHIND_BEST)
    return sorted((n for n, s in scores.items() if s >= least), key=lambda n: -scores[n])


# Vectors of descriptions, of tools that have no examples. One text is about 3 KB.
_described: dict[tuple[str, str], np.ndarray] = {}
_describing: asyncio.Task | None = None
_MAX_DESCRIBED = 5000


async def _describe(model: str, texts: list[str]) -> None:
    try:
        missing = [text for text in dict.fromkeys(texts) if (model, text) not in _described]
        if len(_described) + len(missing) > _MAX_DESCRIBED:
            _described.clear()
            missing = list(dict.fromkeys(texts))
        for start in range(0, len(missing), _BATCH):
            part = missing[start : start + _BATCH]
            vectors = await embeddings.embed_questions(part)
            if vectors is None:
                return  # tried again with a later message
            _described.update(zip(((model, text) for text in part), _unit(vectors)))
    except Exception:
        logger.exception("Tool descriptions could not be prepared")


async def _descriptions(model: str, tools: dict) -> np.ndarray | None:
    """One vector for each tool, or None while they are made in the background."""
    global _describing
    texts = [_shortened(tool.description) for tool in tools.values()]
    if any((model, text) not in _described for text in texts):
        if _describing is None or _describing.done():
            _describing = asyncio.create_task(_describe(model, texts))
        # Shielded: what is ready then helps the next message.
        await asyncio.wait({_describing}, timeout=_TIMEOUT_SECONDS / 2)
        if any((model, text) not in _described for text in texts):
            return None
    return np.stack([_described[model, text] for text in texts])


async def choose_described(message: str, previous: str, available: dict) -> list[str] | None:
    """Tools without examples that fit a message, best first.

    They compete with the tools that have examples, so that a request for a
    presentation is not taken for one to a connected service.
    """
    model = embeddings.get_embedding_model()
    examples = _examples(model) if embeddings.kind(model).chooses_tools else None
    others = {name: tool for name, tool in available.items() if tool.connected}
    if examples is None or not others:
        return None
    vectors = await _descriptions(model, others)
    if vectors is None:
        return None
    everything = np.concatenate([examples, vectors])
    owners = [*_names, *others]
    texts = [message]
    if previous and is_short(message):
        texts.append(f"{previous}\n{message}")
    try:
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            asked = await embeddings.embed_questions([_shortened(text) for text in texts])
    except TimeoutError:
        return None
    if asked is None:
        return None
    for vector in _unit(asked):
        found = _closest(vector, everything, set(available), owners)
        if found:
            return [name for name in found if name in others]
    return []


async def rank(message: str, tools: dict) -> list[str] | None:
    """All of these *tools*, the closest to a message first."""
    model = embeddings.get_embedding_model()
    if not embeddings.kind(model).chooses_tools:
        return None
    known = await _descriptions(model, tools)
    if known is None:
        return None
    try:
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            asked = await embeddings.embed_questions([_shortened(message)])
    except TimeoutError:
        return None
    if asked is None:
        return None
    close = dict(zip(tools, known @ _unit(asked)[0]))
    return sorted(tools, key=lambda name: -close[name])


async def _pick(message: str, examples: np.ndarray, names: set[str]) -> list[str] | None:
    vectors = await embeddings.embed_questions([_shortened(message)])
    return None if vectors is None else _closest(_unit(vectors)[0], examples, names)


async def find(need: str, available: dict) -> str | None:
    """The one of the *available* tools that does what a few words describe.

    None when no tool fits, or when the embedding model cannot tell.
    """
    model = embeddings.get_embedding_model()
    examples = _examples(model) if embeddings.kind(model).chooses_tools else None
    if examples is None or not need.strip():
        return None
    # A tool without examples is found by its own description.
    others = sorted(available.keys() - EXAMPLES.keys())
    connected = {name: available[name] for name in others if available[name].connected}
    known = await _descriptions(model, connected) if connected else None
    if known is not None:
        others = [name for name in others if name not in connected]
        examples = np.concatenate([examples, known])
    owners = [*_names, *(connected if known is not None else ()), *others]
    try:
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            vectors = await embeddings.embed_questions(
                [_shortened(text) for text in (need, *(available[n].description for n in others))]
            )
    except TimeoutError:
        return None
    if vectors is None:
        return None
    matrix = _unit(vectors)
    found = _closest(
        matrix[0],
        np.concatenate([examples, matrix[1:]]),
        set(available),
        owners,
    )
    return found[0] if found else None


async def choose(message, previous, registry, configs, *, limit) -> set[str] | None:
    """Tools to offer for a message, or None when the keywords have to decide.

    *previous* is what the user wrote before, for replies that need it.
    """
    model = embeddings.get_embedding_model()
    if not message.strip() or not embeddings.kind(model).chooses_tools:
        return None
    examples = _examples(model)
    if examples is None:
        return None
    available = routing.enabled_tools(registry, configs)
    # The user's own keywords decide alone about their tool.
    by_meaning = EXAMPLES.keys() & available.keys() - routing.customized_tools(available, configs)
    try:
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            picked = await _pick(message, examples, by_meaning)
            if picked == [] and previous and is_short(message):
                picked = await _pick(f"{previous}\n{message}", examples, by_meaning)
    except TimeoutError:
        logger.info("The embedding model was busy; keywords choose the tools")
        return None
    if picked is None:
        return None
    chosen = routing.select_tools(message, registry, configs, limit=0)  # exact rules only
    always = {name for name in available if configs.get(name, {}).get("always_load", False)}
    # Tools without examples still come from the keywords, when there is room.
    by_words = routing.select_tools(message, registry, configs, limit=limit)
    for name in [*picked, *sorted(by_words - EXAMPLES.keys())]:
        if len(chosen - always) >= limit:
            break
        chosen.add(name)
    return chosen

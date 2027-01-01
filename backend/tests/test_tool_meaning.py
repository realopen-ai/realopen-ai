"""Tools chosen by meaning, with a stand-in for the embedding model."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from app.agent import service, tool_meaning
from app.agent.base import get_tool_registry
from app.agent.bootstrap import register_tools
from app.agent.tool_examples import EXAMPLES, NO_TOOL
from app.agent.tools import config_store
from app.config import settings
from app.services.retrieval import embeddings
from benchmarks.tool_choice import NEEDS, REQUESTS

TOPICS = list(EXAMPLES)


def mark(name):
    """Stands for words that mean a tool, without its name, which has a rule of its own."""
    return f"[{TOPICS.index(name)}]"


QUIZ, WEB, SLIDES = map(mark, ("create_quiz", "use_websearch", "use_pptx_gen"))


def vector(text):
    """Points at the tools whose marks are in the text."""
    found = np.zeros(len(TOPICS) + 1)
    for number, name in enumerate(TOPICS):
        if mark(name) in text or text in EXAMPLES[name]:
            found[number] = 1
    if not found.any():
        found[-1] = 1  # small talk
    return found.tolist()


@pytest.fixture
def model(monkeypatch, tmp_path):
    """Answers for the embedding model; set ``down`` to make it fail."""
    register_tools()
    state = SimpleNamespace(down=False, asked=[], wait=0)

    async def embed(texts):
        state.asked.append(texts)
        await asyncio.sleep(state.wait)
        return None if state.down else [vector(text) for text in texts]

    monkeypatch.setattr(settings, "AGENT_TOOLS_BY_MEANING", True)
    monkeypatch.setattr(settings, "REALOPEN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(embeddings, "embed_questions", embed)
    monkeypatch.setattr(embeddings, "get_embedding_model", lambda: "embeddinggemma:300m")
    monkeypatch.setattr(tool_meaning, "_ready", None)
    monkeypatch.setattr(tool_meaning, "_task", None)
    return state


async def ready():
    await tool_meaning._prepare("embeddinggemma:300m")


async def offered(message, previous="", **options):
    return await service._choose_tools(message, previous, **options) - {"discover_tools"}


@pytest.mark.asyncio
async def test_a_request_gets_its_tool_without_any_keyword(model):
    await ready()
    assert await offered(f"Prüf mich ab {QUIZ}") == {"create_quiz"}
    assert await offered("Hallo!") == set()


@pytest.mark.asyncio
async def test_the_message_is_compared_once_and_whole(model):
    await ready()
    model.asked.clear()
    message = f"a b c d {WEB} e f g h i j k {SLIDES} l m n o"
    assert await offered(message) == {"use_websearch", "use_pptx_gen"}
    assert model.asked == [[message]]


@pytest.mark.asyncio
async def test_a_tool_is_found_by_saying_what_is_needed(model):
    await ready()
    tools = {tool.name: tool for tool in get_tool_registry().all_tools()}
    assert await tool_meaning.find(f"faire un test {QUIZ}", tools) == "create_quiz"
    # Without examples, its description counts.
    assert await tool_meaning.find(tools["export_artifact"].description, tools)
    assert await tool_meaning.find("hello", {"use_websearch": tools["use_websearch"]}) is None
    model.down = True
    assert await tool_meaning.find(WEB, tools) is None


@pytest.mark.asyncio
async def test_a_short_reply_is_read_with_the_message_before(model):
    await ready()
    before = f"Shall I make one? {QUIZ}"
    assert await offered("Oui, vas-y", before) == {"create_quiz"}
    assert await offered("Oui, mais je voulais surtout te dire merci", before) == set()


@pytest.mark.asyncio
async def test_exact_rules_stay(model, monkeypatch):
    await ready()
    assert "use_webfetch" in await offered("https://example.com/a")
    configs = config_store.get_all_tool_configs()
    changed = {**configs, "create_quiz": {**configs["create_quiz"], "tags": ["blue moon"]}}
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: changed)
    assert "create_quiz" in await offered("blue moon")
    assert "create_quiz" not in await offered(QUIZ)
    changed["create_quiz"] = {**changed["create_quiz"], "enabled": False}
    assert "create_quiz" not in await offered(f"blue moon {QUIZ}")


@pytest.mark.asyncio
async def test_no_more_tools_than_the_limit(model):
    await ready()
    everything = " ".join(map(mark, TOPICS))
    assert len(await offered(everything)) == settings.AGENT_TOOL_ROUTING_MAX_TOOLS


@pytest.mark.asyncio
async def test_keywords_decide_until_the_examples_are_ready(model):
    message = "make me an excel spreadsheet"
    assert await offered(message) == service._select_tools(message) - {"discover_tools"}
    await tool_meaning._task
    assert await offered(QUIZ) == {"create_quiz"}


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", ["down", "slow", "broken"])
async def test_keywords_decide_when_the_model_does_not_answer(model, monkeypatch, trouble):
    await ready()
    if trouble == "down":
        model.down = True
    elif trouble == "slow":
        model.wait = 5
        monkeypatch.setattr(tool_meaning, "_TIMEOUT_SECONDS", 0.01)
    else:
        monkeypatch.setattr(tool_meaning, "_pick", None)
    message = "make me an excel spreadsheet"
    assert "use_excel_gen" in await offered(message)


@pytest.mark.asyncio
async def test_a_failed_preparation_is_tried_again(model):
    model.down = True
    await offered("hello")
    await tool_meaning._task
    model.down = False
    await offered("hello")
    await tool_meaning._task
    assert await offered(QUIZ) == {"create_quiz"}


@pytest.mark.asyncio
async def test_the_examples_are_kept_on_disk(model, monkeypatch, tmp_path):
    await ready()
    (kept,) = (tmp_path / "cache/tool-examples").iterdir()
    model.asked.clear()
    monkeypatch.setattr(tool_meaning, "_ready", None)
    await ready()
    assert not model.asked and await offered(QUIZ) == {"create_quiz"}
    kept.write_bytes(b"broken")
    monkeypatch.setattr(tool_meaning, "_ready", None)
    await ready()
    assert await offered(QUIZ) == {"create_quiz"}


@pytest.mark.asyncio
async def test_calls_commands_and_other_models_go_by_keywords(model, monkeypatch):
    await ready()
    model.asked.clear()
    await offered("hello", voice=True)
    await offered("/web hello")
    monkeypatch.setattr(embeddings, "get_embedding_model", lambda: "nomic-embed-text:v1.5")
    await offered("hello")
    monkeypatch.setattr(settings, "AGENT_TOOLS_BY_MEANING", False)
    await offered("hello")
    assert not model.asked


def test_long_messages_are_cut_to_their_start_and_end():
    text = tool_meaning._shortened("ask " + "pasted " * 5000 + "end")
    assert text.startswith("ask") and text.endswith("end") and len(text) <= 1300
    assert len(tool_meaning._shortened("字" * 5000)) <= 1300


def test_examples_belong_to_tools_and_are_not_the_requests_of_the_comparison():
    register_tools()
    known = {tool.name for tool in get_tool_registry().all_tools()}
    assert EXAMPLES.keys() <= known
    texts = {text.casefold() for texts in (NO_TOOL, *EXAMPLES.values()) for text in texts}
    requests = json.loads(REQUESTS.read_text(encoding="utf-8"))
    assert not texts & {request["message"].casefold() for request in requests}
    for request in requests:
        assert set(request.get("any_of") or request.get("all_of") or ()) <= known


@pytest.mark.asyncio
async def test_questions_are_asked_once_and_together(monkeypatch):
    asked = []

    def answer(request):
        body = json.loads(request.content)
        asked.append(body["input"])
        return httpx.Response(200, json={"embeddings": [[1.0, 2.0] for _ in body["input"]]})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        embeddings.httpx,
        "AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(answer), **options),
    )
    monkeypatch.setattr(embeddings, "_ollama_embed_down", False)
    monkeypatch.setattr(embeddings, "_EMBED_SEMAPHORE", None)
    embeddings.clear_embedding_cache()
    assert await embeddings.embed_questions(["a", "b", "a"]) == [[1.0, 2.0]] * 3
    assert await embeddings.embed_questions(["b"]) == [[1.0, 2.0]]
    assert await embeddings.get_embedding("a", question=True) == [1.0, 2.0]
    assert len(asked) == 1 and len(asked[0]) == 2
    embeddings.clear_embedding_cache()


def test_described_needs_name_known_tools_and_are_not_examples():
    register_tools()
    known = {tool.name for tool in get_tool_registry().all_tools()}
    texts = {text.casefold() for texts in EXAMPLES.values() for text in texts}
    for item in json.loads(NEEDS.read_text(encoding="utf-8")):
        assert item["tool"] is None or item["tool"] in known
        assert item["need"].casefold() not in texts

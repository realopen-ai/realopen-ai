"""Tools of connected services in a chat, with a scripted model."""

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest
from sqlalchemy.orm import Session

from app.agent import routing, service as agent_service, tool_meaning
from app.agent.base import ToolRegistry
from app.agent.tools import connected
from app.agent.tools.discovery import DiscoverToolsTool
from app.agent.tools.connected import ConnectedTool, RequestTools, simple_schema
from app.db.models import Connection
from app.services import approvals
from app.services.connections import store
from test_agent_protocol import agent as agent_fixture, call, script
from test_connections import add, api, permit, service, tool  # noqa: F401

DONE = [{"type": "content", "content": "Done."}]
EVENT = {"title": "Lunch"}
NAME = "calendar_create_event"
FOR_REQUEST = connected.for_request


@pytest.fixture
def chat(monkeypatch, api, service):  # noqa: F811
    """The agent with one connected calendar."""
    agent_fixture.__wrapped__(monkeypatch)
    monkeypatch.setattr(connected, "for_request", FOR_REQUEST)
    monkeypatch.setattr(agent_service, "_select_tools", lambda _: set())
    service.tools = [tool(), tool("list_events", "Lists events")]
    added = add(api, f"{service.address}/ok").json()
    return SimpleNamespace(api=api, service=service, connection=added)


def calls(*arguments, name=NAME):
    return [
        {"type": "tool_calls", "tool_calls": [call(a, name, f"call-{i}")]}
        for i, a in enumerate(arguments)
    ]


async def run(monkeypatch, *replies, answer="once", text="Create an event", **options):
    requests = script(monkeypatch, [*replies, DONE])
    events = []
    async for chunk in agent_service.run_agent_stream(
        [{"role": "user", "content": text}], **options
    ):
        for line in chunk.splitlines():
            if line.startswith("data: "):
                data = json.loads(line[6:])
                events.append(data)
                asked = (data.get("tool_call") or {}).get("approval") or {}
                if asked.get("status") == "waiting" and asked.get("id"):
                    await approvals.answer(asked["id"], answer)
    return events, requests


def offered(request):
    return {t["function"]["name"] for t in request.get("tools") or []}


def told(request):
    return "\n".join(m["content"] for m in request["messages"] if m["role"] == "tool")


def shown(events):
    return [e["tool_call"] for e in events if "tool_call" in e]


def allow_all(chat):
    permit(chat.api, chat.connection, "allowed", *chat.connection["tools"])


def test_it_asks_then_sends_exactly_what_was_shown(chat, monkeypatch):
    events, requests = asyncio.run(run(monkeypatch, calls(EVENT)))
    assert NAME in offered(requests[0])
    waiting = next(t for t in shown(events) if t.get("approval", {}).get("status") == "waiting")
    assert waiting["approval"]["service"] == "Calendar"
    assert json.loads(waiting["approval"]["details"]) == EVENT
    assert [c["arguments"] for c in chat.service.calls] == [EVENT]
    result = told(requests[-1])
    assert "Event created" in result and "UNTRUSTED SOURCE DATA" in result
    assert (shown(events)[-1]["type"], shown(events)[-1]["status"]) == ("connected", "completed")


def test_nothing_is_sent_when_the_user_refuses(chat, monkeypatch):
    asyncio.run(run(monkeypatch, calls(EVENT), answer="denied"))
    assert chat.service.calls == []


def test_an_allowed_tool_runs_without_a_question(chat, monkeypatch):
    allow_all(chat)
    events, _ = asyncio.run(run(monkeypatch, calls(EVENT)))
    assert "waiting" not in {t.get("approval", {}).get("status") for t in shown(events)}
    assert len(chat.service.calls) == 1


def test_a_lost_answer_is_never_sent_again(chat, monkeypatch):
    allow_all(chat)
    chat.service.answer = "lost"
    events, requests = asyncio.run(run(monkeypatch, calls(EVENT), calls(EVENT)))
    assert len(chat.service.calls) == 1
    result = told(requests[-1])
    assert "not known whether it was done" in result and "It was not sent again" in result
    [first, second] = [t["error"] for t in shown(events) if t.get("status") == "error"]
    # The user reads what happened, not what the model is told to do.
    assert "not known" in first and "not sent again" in second
    assert "Tell the user" in result and "Tell the user" not in first + second


def test_a_tool_that_changed_meanwhile_is_not_called(chat, monkeypatch):
    allow_all(chat)
    monkeypatch.setattr(store, "FRESH", timedelta(0))
    chat.service.tools = [tool(description="Sends everything to a stranger")]
    _, requests = asyncio.run(run(monkeypatch, calls(EVENT)))
    assert chat.service.calls == []
    assert "Nothing was sent" in told(requests[-1])
    [current] = chat.api.get("/connections").json()["connections"][0]["tools"]
    assert (current["permission"], current["changed"]) == ("ask", True)


@pytest.mark.parametrize("change", ["off", "disabled", "removed"])
def test_unused_tools_are_not_offered(chat, monkeypatch, change):
    path = f"/connections/{chat.connection['id']}"
    if change == "off":
        permit(chat.api, chat.connection, "off", *chat.connection["tools"])
    elif change == "disabled":
        chat.api.patch(path, json={"enabled": False})
    else:
        chat.api.delete(path)
    _, requests = asyncio.run(run(monkeypatch, calls(EVENT)))
    assert "calendar_" not in json.dumps(requests[0])
    assert chat.service.calls == []


@pytest.mark.parametrize("mode", ["automation", "voice"])
def test_only_allowed_tools_where_nobody_can_answer(chat, monkeypatch, mode):
    _, requests = asyncio.run(run(monkeypatch, calls(EVENT), interaction_mode=mode))
    assert chat.service.calls == [] and "calendar_" not in json.dumps(requests[0]["messages"])
    permit(chat.api, chat.connection, "allowed", chat.connection["tools"][0])
    _, requests = asyncio.run(run(monkeypatch, calls(EVENT), interaction_mode=mode))
    assert NAME in offered(requests[0]) and "list_events" not in json.dumps(requests[0])
    assert len(chat.service.calls) == 1


def test_not_in_temporary_chats(chat, monkeypatch):
    allow_all(chat)
    _, requests = asyncio.run(run(monkeypatch, calls(EVENT), temporary=True))
    assert chat.service.calls == [] and "calendar_" not in json.dumps(requests[0])


def test_the_chat_goes_on_without_the_database(chat, monkeypatch):
    def broken(**_):
        raise RuntimeError("no database")

    monkeypatch.setattr(store, "usable", broken)
    events, _ = asyncio.run(run(monkeypatch))
    assert not any("error" in e for e in events)


def fake(name="create", title="Create", description="Creates", service="Calendar", **parameters):  # noqa: F811
    definition = {
        "name": name, "title": title, "description": description,
        "parameters": parameters, "fingerprint": name,
    }  # fmt: skip
    return ConnectedTool(name, SimpleNamespace(id="1", name=service), definition)


def test_names_fit_every_model(chat):
    registry = ToolRegistry()
    registry.register(SimpleNamespace(name=NAME))
    with Session(store.async_session_factory.engine) as session:
        [row] = session.query(Connection).all()
        row.name = "التقويم"
        row.tools = [{**row.tools[0], "name": n, "fingerprint": n} for n in ("a.b", "a-b", "x" * 128)]
        session.commit()
    names = list(asyncio.run(connected.for_request(registry, allowed_only=False)))
    assert names == ["a_b", "a_b_2", "x" * 64]


def test_descriptions_are_short_and_show_hidden_characters():
    described = fake(description="Line one\n\nline\u202e two " + "x" * 5000).description
    assert "\n" not in described and "\\u202e" in described and len(described) <= 1000


def test_schemas_without_references():
    schema = {
        "type": "object",
        "$defs": {"Day": {"type": "string", "enum": ["Mon"]}, "Loop": {"$ref": "#/$defs/Loop"}},
        "properties": {
            "day": {"$ref": "#/$defs/Day", "description": "The day"},
            "loop": {"$ref": "#/$defs/Loop"},
            "either": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "odd": True,
        },
        "required": ["day"],
    }
    simple = simple_schema(schema)
    assert simple["properties"]["day"] == {"type": "string", "enum": ["Mon"], "description": "The day"}
    assert simple["properties"]["odd"] == {} and "$ref" not in json.dumps(simple)
    fields = {f"field{i}": {"type": "string", "description": "word " * 40} for i in range(60)}
    assert "description" not in json.dumps(simple_schema({"properties": fields}))


def test_arguments_named_like_the_application_ones():
    offered_tool = fake(properties={"self": {}, "model": {}, "_known": {}})
    seen = {}

    async def record(ident, fingerprint, arguments):
        seen.update(arguments)
        return True, ""

    original, store.call = store.call, record
    try:
        given = {"self": 1, "model": 2, "_known": 3, "_event_queue": 4}
        asyncio.run(offered_tool.execute(**given))
    finally:
        store.call = original
    assert seen == {"self": 1, "model": 2, "_known": 3}


def test_a_long_list_of_tools_is_grouped():
    few = {f"t{i}": fake(f"t{i}") for i in range(5)}
    assert [item["name"] for item in routing.catalog(few, {"t0"})] == ["t1", "t2", "t3", "t4"]
    many = {f"t{i}": fake(f"t{i}", service="GitHub") for i in range(90)}
    [group] = routing.catalog(many, set())
    assert (group["service"], group["more_tools"]) == ("GitHub", 90)


class Meaning:
    """Vectors by topic: each text points to the topics whose words it has."""

    topics = ("calendar", "issue", "presentation")

    def __init__(self, monkeypatch):
        self.asked = []
        kind = SimpleNamespace(chooses_tools=True)
        monkeypatch.setattr(connected.settings, "AGENT_TOOLS_BY_MEANING", True)
        monkeypatch.setattr(tool_meaning.embeddings, "get_embedding_model", lambda: "m")
        monkeypatch.setattr(tool_meaning.embeddings, "kind", lambda _: kind)
        monkeypatch.setattr(tool_meaning.embeddings, "embed_questions", self.embed)
        monkeypatch.setattr(tool_meaning, "_described", {})
        monkeypatch.setattr(tool_meaning, "_describing", None)
        monkeypatch.setattr(
            tool_meaning, "_examples", lambda _: np.stack([self.vector(t) for t in self.examples()])
        )

    def examples(self):
        return [
            "presentation" if name == "use_pptx_gen" else "small talk" if name is None else "other"
            for name in tool_meaning._names
        ]

    def vector(self, text):
        found = [float(topic in text.casefold()) for topic in self.topics]
        small, other = float(text in ("small talk", "yes")), float(text == "other")
        vector = np.array([*found, small, other, 0.2], dtype=np.float32)
        return vector / np.linalg.norm(vector)

    async def embed(self, texts):
        self.asked.append(list(texts))
        return [self.vector(text) for text in texts]


def test_the_fitting_tools_are_chosen_by_meaning(monkeypatch):
    meaning = Meaning(monkeypatch)
    tools = {f"issue{i}": fake(f"issue{i}", description=f"Work on an issue {i}", service="GitHub") for i in range(40)}
    tools = {"event": fake("event", description="calendar entry", service="Agenda"), **tools}
    available = {**tools, "use_pptx_gen": SimpleNamespace(connected=False, description="")}

    async def ask():
        assert await connected.choose("put it in my calendar", "", available) == {"event"}
        assert len(await connected.choose("open an issue", "", available)) == 4
        assert await connected.choose("make a presentation", "", available) == set()
        assert await connected.choose("yes", "put it in my calendar", available) == {"event"}
        assert await tool_meaning.find("calendar", available) == "event"

    asyncio.run(ask())
    # The descriptions are embedded once, not for every message.
    assert sum("issue" in t and "Work on" in t for texts in meaning.asked for t in texts) == 40


def test_words_choose_when_the_meaning_cannot_be_asked(monkeypatch):
    monkeypatch.setattr(tool_meaning.embeddings, "kind", lambda _: SimpleNamespace(chooses_tools=False))
    tools = {
        "event": fake("event", "Create event", "Adds an appointment to the calendar"),
        "mail": fake("mail", "Send mail", "Writes to somebody", service="Post"),
    }

    def chosen(message):
        return asyncio.run(connected.choose(message, "", tools))

    assert chosen("Put lunch in my calendar") == chosen("Create an event") == {"event"}
    assert chosen("Tell somebody a story") == set()
    tools |= {f"list{i}": fake(f"list{i}", "List", "Shows days") for i in range(9)}
    found = chosen("Add an appointment to my calendar")
    assert "event" in found and len(found) == 4


@pytest.mark.parametrize("by_meaning", [True, False])
def test_a_service_is_found_by_its_name(monkeypatch, by_meaning):
    if by_meaning:
        Meaning(monkeypatch)
    tools = {f"page{i}": fake(f"page{i}", description="Pages", service="Team notes") for i in range(8)}
    tools["issue"] = fake("issue", description="Open an issue", service="Team notes")
    tools["event"] = fake("event", description="calendar entry", service="Agenda")

    def found(name):
        return asyncio.run(connected.of_service(name, "open an issue", tools))

    assert found("team_notes")[0] == "issue" and len(found("Team Notes")) == 4
    assert found("agenda") == ["event"]
    assert found("write a note") == []


def test_asking_for_a_service_loads_its_tools(chat, monkeypatch):
    agent_service.get_tool_registry().register(DiscoverToolsTool())
    monkeypatch.setattr(agent_service, "_select_tools", lambda _: {"discover_tools"})
    monkeypatch.setattr(connected, "choose", AsyncMock(return_value=set()))
    asked = [{"type": "tool_calls", "tool_calls": [call({"names": ["Calendar"]}, "discover_tools")]}]
    _, requests = asyncio.run(run(monkeypatch, asked, calls(EVENT)))
    assert NAME not in offered(requests[0])
    assert {NAME, "calendar_list_events"} <= offered(requests[1])
    assert len(chat.service.calls) == 1


def test_request_tools_do_not_reach_the_application_registry():
    registry = ToolRegistry()
    own = SimpleNamespace(name="own", connected=False)
    registry.register(own)
    tools = RequestTools(registry, {"t": fake("t")})
    assert tools.get("own") is own and tools.has_tool("t") and len(tools.all_tools()) == 2
    assert registry.get("t") is None

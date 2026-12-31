"""Nothing protected runs before the user has allowed exactly that."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent import service
from app.agent.base import BaseTool, ToolResult, ToolType
from app.api.approvals import router
from app.db.models import AppState
from app.services import approvals
from app.services.approvals import Approval
from app.services.chat.blocks import BlockBuilder
from test_agent_protocol import agent as agent_fixture, call, script

ACTION = Approval("Calendar", "Create event", "calendar:create:v1")
ARGUMENTS = {"id": "mine", "title": "Lunch", "status": "completed"}
DONE = [{"type": "content", "content": "Done."}]


class SendTool(BaseTool):
    name = "send"
    description = "Send something"
    tool_type = ToolType.TOOL_ACCESS

    def __init__(self):
        self.sent = []

    def get_parameters(self):
        return {name: {"type": "string"} for name in ARGUMENTS}

    def get_required_params(self):
        return []

    def approval(self, kwargs):
        kwargs["title"] = "changed while asking"
        return ACTION

    async def execute(self, **kwargs):
        self.sent.append({k: v for k, v in kwargs.items() if not k.startswith("_")})
        return ToolResult(True, "sent")


class Session_:
    """The few async calls the service makes, on a real database."""

    def __init__(self, session):
        self.session = session

    async def get(self, *args):
        return self.session.get(*args)

    async def scalars(self, statement):
        return self.session.scalars(statement).all()

    async def execute(self, statement):
        return self.session.execute(statement)


class Factory:
    def __init__(self, engine):
        self.engine = engine

    @asynccontextmanager
    async def __call__(self):
        with Session(self.engine) as session:
            yield Session_(session)

    @asynccontextmanager
    async def begin(self):
        with Session(self.engine) as session:
            yield Session_(session)
            session.commit()


@pytest.fixture
def database(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    AppState.__table__.create(engine)
    monkeypatch.setattr(approvals, "async_session_factory", Factory(engine))
    yield engine
    engine.dispose()


@pytest.fixture
def tool(monkeypatch, database):
    agent_fixture.__wrapped__(monkeypatch)
    tool = SendTool()
    service.get_tool_registry().register(tool)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"send"})
    monkeypatch.setattr(service, "AUTOMATION_TOOLS", {"send"})
    return tool


def calls(*arguments):
    return [
        {"type": "tool_calls", "tool_calls": [call(a, "send", f"call-{i}")]}
        for i, a in enumerate(arguments)
    ]


async def run(reply, **options):
    """Run the agent and answer each question with `reply(event)`."""
    events = []
    async for item in service.run_agent_stream(
        [{"role": "user", "content": "Send it"}], model="qwen3:4b", **options
    ):
        event = json.loads(item.removeprefix("data: "))
        events.append(event)
        approval = (event.get("tool_call") or {}).get("approval") or {}
        if approval.get("status") == "waiting":
            # Answered while the agent waits, not before.
            asyncio.get_running_loop().call_later(
                0.01, lambda a=approval: asyncio.ensure_future(reply(a))
            )
    return events


def statuses(events):
    return [
        event["tool_call"]["approval"]["status"]
        for event in events
        if (event.get("tool_call") or {}).get("approval")
    ]


def answering(decision):
    async def reply(approval):
        assert await approvals.answer(approval["id"], decision)

    return reply


@pytest.mark.asyncio
async def test_exactly_what_was_shown_runs_after_the_answer(monkeypatch, tool):
    script(monkeypatch, [calls(ARGUMENTS), DONE])
    seen = []

    async def reply(approval):
        seen.append(approval)
        assert tool.sent == []
        assert await approvals.answer(approval["id"], "once")
        assert not await approvals.answer(approval["id"], "once")

    events = await run(reply)
    assert json.loads(seen[0]["details"]) == ARGUMENTS
    assert tool.sent == [ARGUMENTS]
    assert statuses(events) == ["waiting", "once"]
    started = next(e["tool_call"] for e in events if e.get("tool_call"))
    assert started["id"] != "mine" and started["title"] == "Calling send"
    builder = BlockBuilder()
    for event in events:
        builder.apply_agent_event(event)
    saved = [b["tool_call"] for b in builder.to_db_blocks() if b["type"] == "tool_call"]
    assert [(c["approval"]["status"], c["status"]) for c in saved] == [("once", "completed")]
    assert "id" not in saved[0]["approval"]
    assert not await approvals.always_allowed(ACTION)


@pytest.mark.asyncio
async def test_refused_action_is_not_asked_again_in_the_same_answer(monkeypatch, tool):
    captured = script(monkeypatch, [calls(ARGUMENTS), calls({"title": "Dinner"}), DONE])
    events = await run(answering("denied"))
    assert tool.sent == []
    assert statuses(events) == ["waiting", "denied", "denied", "denied"]
    assert "the user did not allow it" in json.dumps(captured[1]["messages"])


@pytest.mark.asyncio
async def test_no_answer_sends_nothing(monkeypatch, tool):
    monkeypatch.setattr(approvals, "WAIT_SECONDS", 0.05)
    script(monkeypatch, [calls(ARGUMENTS), DONE])

    async def silent(approval):
        pass

    assert statuses(await run(silent)) == ["waiting", "expired"]
    assert tool.sent == []


@pytest.mark.asyncio
async def test_stopping_the_answer_closes_the_question(monkeypatch, tool):
    script(monkeypatch, [calls(ARGUMENTS), DONE])
    asked = asyncio.Event()
    seen = []

    async def reply(approval):
        seen.append(approval["id"])
        asked.set()

    task = asyncio.create_task(run(reply))
    await asyncio.wait_for(asked.wait(), 5)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not await approvals.answer(seen[0], "once")
    assert tool.sent == []


@pytest.mark.asyncio
async def test_always_allowed_needs_no_question_until_the_action_changes(monkeypatch, tool):
    script(monkeypatch, [calls(ARGUMENTS), DONE] * 2)
    assert statuses(await run(answering("always"))) == ["waiting", "always"]
    script(monkeypatch, [calls({"title": "Dinner"}), DONE])
    assert statuses(await run(answering("denied"))) == ["always"]
    assert tool.sent == [ARGUMENTS, {"title": "Dinner"}]
    changed = Approval(ACTION.service, ACTION.action, "calendar:create:v2")
    assert not await approvals.always_allowed(changed)


@pytest.mark.asyncio
async def test_automations_only_run_what_is_always_allowed(monkeypatch, tool):
    script(monkeypatch, [calls(ARGUMENTS), DONE])
    events = await run(answering("once"), interaction_mode="automation")
    assert set(statuses(events)) == {"unavailable"}
    assert tool.sent == []
    await approvals._remember(ACTION)
    script(monkeypatch, [calls(ARGUMENTS), DONE])
    await run(answering("once"), interaction_mode="automation")
    assert tool.sent == [ARGUMENTS]


@pytest.mark.asyncio
async def test_a_choice_that_cannot_be_saved_can_be_made_again(monkeypatch, database):
    question = approvals.open_question(ACTION)

    async def broken(approval):
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(approvals, "_remember", broken)
        with pytest.raises(OSError):
            await approvals.answer(question.id, "always")
    assert await approvals.answer(question.id, "always")
    assert await approvals.wait(question) == "always"


@pytest.mark.asyncio
async def test_unreadable_choices_mean_asking(monkeypatch):
    def broken():
        raise OSError

    monkeypatch.setattr(approvals, "async_session_factory", broken)
    assert not await approvals.always_allowed(ACTION)


def test_hidden_characters_are_shown():
    shown = approvals.view(
        Approval("Mail\u202e", "Send", "k"), {"to": "a\u200bb", "text": "مرحبا"}, "waiting"
    )
    assert shown["service"] == "Mail\\u202e"
    assert "a\\u200bb" in shown["details"] and "مرحبا" in shown["details"]


def test_api_lists_and_withdraws_permissions(database):
    asyncio.run(approvals._remember(ACTION))
    app = FastAPI()
    app.include_router(router, prefix="/api")
    client = TestClient(app)
    actions = client.get("/api/approvals/always").json()["actions"]
    assert [(a["service"], a["action"]) for a in actions] == [("Calendar", "Create event")]
    path = f"/api/approvals/always/{actions[0]['id']}"
    assert client.delete(path).status_code == 204
    assert client.delete(path).status_code == 404
    assert client.get("/api/approvals/always").json() == {"actions": []}
    assert client.post("/api/approvals/unknown", json={"decision": "once"}).status_code == 404
    assert client.post("/api/approvals/unknown", json={"decision": "yes"}).status_code == 422


def test_built_in_tools_run_without_asking():
    for tool in service.get_tool_registry().all_tools():
        assert type(tool).approval is BaseTool.approval

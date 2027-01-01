"""Follow-up questions see what tools found for earlier messages."""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from app.agent import earlier_results, service
from app.agent.base import ToolRegistry
from app.core.prompt_security import GUARD_OPEN
from app.db.models import Message
from test_agent_protocol import agent, run, script  # noqa: F401

CHAT = str(uuid.uuid4())
ISSUE = "#5 Voice speeds up. Body: happens with the German model."


def used(output=ISSUE, **changes):
    call = {"id": "t1", "type": "connected", "status": "completed", "title": "List issues"}
    call |= {"output": output, "approval": {"service": "GitHub", "details": '{\n "repo": "app"\n}'}}
    return {"type": "tool_call", "tool_call": call | changes}


def reply(content, *blocks, age=0):
    return Message(
        id=uuid.uuid4(),
        conversation_id=uuid.UUID(CHAT),
        role="assistant",
        content=content,
        blocks=list(blocks),
        created_at=datetime(2027, 1, 1) - timedelta(minutes=age),
    )


def database(*newest_first):
    asked = []

    async def scalars(statement):
        asked.append(str(statement.compile(dialect=postgresql.dialect())))
        return list(newest_first)

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(
            commit=AsyncMock(), scalar=AsyncMock(return_value=None), scalars=scalars
        )

    session.asked = asked
    return session


def sent(*replies):
    return [{"role": "assistant", "content": text} for text in replies]


@pytest.mark.asyncio
async def test_the_latest_replies_with_tools_are_found():
    plain = reply("You are welcome.", {"type": "text", "content": "You are welcome."})
    rows = [plain, *(reply(f"Answer {n}", used(f"result {n}")) for n in (3, 2, 1))]
    session = database(*rows)
    found = await earlier_results.for_chat(
        session, CHAT, sent("Answer 1", "Answer 2", " Answer 3\n", "You are welcome.")
    )
    assert [calls[0]["output"] for calls in found] == ["result 3", "result 2"]
    assert "WITH RECURSIVE" in session.asked[0] and "messages.role" in session.asked[0]


@pytest.mark.asyncio
async def test_a_reply_that_is_written_again_is_left_out():
    session = database(reply("Replaced", used("new")), reply("Kept", used("old")))
    found = await earlier_results.for_chat(session, CHAT, sent("Kept"))
    assert [calls[0]["output"] for calls in found] == ["old"]


@pytest.mark.asyncio
async def test_nothing_is_read_without_earlier_replies():
    session = database(reply("Kept", used()))
    assert await earlier_results.for_chat(session, CHAT, [{"role": "user", "content": "Hi"}]) == []
    assert await earlier_results.for_chat(session, None, sent("Kept")) == []
    assert session.asked == []


@pytest.mark.asyncio
async def test_steps_of_the_app_and_unfinished_calls_are_left_out():
    row = reply(
        "Done",
        used(type="tool_access"),
        used(type="tool_output"),
        used(status="running"),
        {"type": "thinking", "content": "Hm"},
    )
    assert await earlier_results.for_chat(database(row), CHAT, sent("Done")) == []


def test_the_description_says_what_was_asked_and_found():
    text = earlier_results.describe([[used()["tool_call"]]], 4000)
    assert 'GitHub: List issues (completed), asked: {"repo": "app"}' in text
    assert ISSUE in text and "not shown" not in text


def test_a_failed_call_is_not_shown_as_done():
    call = used(None, status="error", error="Not allowed")["tool_call"]
    text = earlier_results.describe([[call]], 4000)
    assert "(error)" in text and "Not allowed" in text


def test_long_results_share_the_room_and_say_they_are_cut():
    calls = [used(c * n)["tool_call"] for c, n in (("x", 9000), ("y", 100), ("z", 9000))]
    text = earlier_results.describe([calls, [used("w" * 9000)["tool_call"]]], 4000)
    assert text.count("y") > 99
    assert text.count("x" * 1450) == text.count("z" * 1450) == 1
    assert text.count("more characters not shown") == 3
    assert len(text) < 4800


def context(request):
    return [m["content"] for m in request["messages"] if "tools already used" in str(m["content"])]


TURN = [
    {"role": "user", "content": "Which issues are open?"},
    {"role": "assistant", "content": "One: #5. Shall I show its details?"},
    {"role": "user", "content": "yes please"},
]


@pytest.mark.asyncio
async def test_a_follow_up_sees_the_result_as_data(agent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        service, "async_session_factory", database(reply(TURN[1]["content"], used()))
    )
    requests = script(monkeypatch, [[{"type": "content", "content": "German model."}]])
    await run(TURN, conversation_id=CHAT)
    (shown,) = context(requests[0])
    assert ISSUE in shown and GUARD_OPEN in shown
    contents = [str(m["content"]) for m in requests[0]["messages"]]
    assert contents.index(shown) < next(i for i, c in enumerate(contents) if "yes please" in c)


@pytest.mark.asyncio
async def test_an_automation_does_not_look_back(agent, monkeypatch):  # noqa: F811
    look = AsyncMock(return_value=[[used()["tool_call"]]])
    monkeypatch.setattr(service.earlier_results, "for_chat", look)
    requests = script(monkeypatch, [[{"type": "content", "content": "Done."}]])
    await run(TURN, conversation_id=CHAT, interaction_mode="automation")
    assert len(requests) == 1
    look.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_command_with_chosen_files_uses_only_those(agent, monkeypatch):  # noqa: F811
    chosen = uuid.uuid4()
    look = AsyncMock(return_value=[[used()["tool_call"]]])
    source = {"id": str(chosen), "document_id": str(uuid.uuid4()), "title": "Report"}
    monkeypatch.setattr(service.earlier_results, "for_chat", look)
    monkeypatch.setattr(service, "list_sources", AsyncMock(return_value=[source]))
    registry = ToolRegistry()
    for name in ("create_study_note", "rag_search"):
        tool = type(agent)()
        tool.name = name
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    requests = script(monkeypatch, [[{"type": "content", "content": "Done."}]])
    await run(
        [*TURN[:2], {"role": "user", "content": "/note What it says"}],
        conversation_id=CHAT,
        selected_source_ids=[chosen],
    )
    assert len(requests) == 1
    look.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_database_problem_does_not_stop_the_answer(agent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        service.earlier_results, "for_chat", AsyncMock(side_effect=RuntimeError("down"))
    )
    requests = script(monkeypatch, [[{"type": "content", "content": "Done."}]])
    await run(TURN, conversation_id=CHAT)
    assert len(requests) == 1 and context(requests[0]) == []

"""A chat keeps its tools, so that the model can reuse what it has read."""

import json
from unittest.mock import AsyncMock

import pytest

from app.agent import offered_tools, service
from app.agent.base import ToolRegistry
from test_agent_protocol import agent, call, run, script  # noqa: F401

CHAT = "0f2f1c0e-3c53-4b6c-9f53-0d6f3c1c9a11"
ANSWER = [{"type": "content", "content": "Done."}]


@pytest.fixture(autouse=True)
def forget():
    offered_tools._chats.clear()
    yield
    offered_tools._chats.clear()


@pytest.fixture
def tools(agent, monkeypatch):  # noqa: F811
    """Four tools; the one named in "always" comes with every message."""
    registry = ToolRegistry()
    for name in ("alpha", "beta", "memory", "zeta"):
        tool = type(agent)()
        tool.name = name
        registry.register(tool)
    configs = {"memory": {"enabled": True, "always_load": True}}
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service.config_store, "get_all_tool_configs", lambda: configs)
    chosen = AsyncMock(return_value={"memory", "zeta"})
    monkeypatch.setattr(service, "_choose_tools", chosen)
    monkeypatch.setattr(
        service, "_select_tools", lambda text: {"memory", *({"alpha"} if "alpha" in text else ())}
    )
    return chosen


def offered(request):
    return [schema["function"]["name"] for schema in request["tools"]]


async def ask(monkeypatch, text, *replies, **options):
    requests = script(monkeypatch, [*replies, ANSWER])
    await run([{"role": "user", "content": text}], **{"conversation_id": CHAT, **options})
    return requests


LONG = "Please tell me everything about this subject"


@pytest.mark.asyncio
async def test_a_short_reply_keeps_the_tools(tools, monkeypatch):
    first = await ask(monkeypatch, LONG)
    tools.return_value = {"memory", "beta"}
    second = await ask(monkeypatch, "yes please")
    assert offered(first[0]) == offered(second[0]) == ["memory", "zeta"]
    assert json.dumps(first[0]["tools"]) == json.dumps(second[0]["tools"])
    assert tools.await_count == 1


@pytest.mark.asyncio
async def test_a_short_reply_can_name_another_tool(tools, monkeypatch):
    await ask(monkeypatch, LONG)
    requests = await ask(monkeypatch, "now alpha")
    assert set(offered(requests[0])) == {"alpha", "memory", "zeta"}


@pytest.mark.asyncio
async def test_a_message_that_needs_less_keeps_the_same_start(tools, monkeypatch):
    await ask(monkeypatch, LONG)
    tools.return_value = {"memory"}
    assert offered((await ask(monkeypatch, LONG))[0]) == ["memory", "zeta"]


@pytest.mark.asyncio
async def test_a_new_need_drops_the_old_tools(tools, monkeypatch):
    await ask(monkeypatch, LONG)
    tools.return_value = {"memory", "alpha"}
    assert offered((await ask(monkeypatch, LONG))[0]) == ["memory", "alpha"]


@pytest.mark.asyncio
async def test_other_chats_and_commands_choose_for_themselves(tools, monkeypatch):
    await ask(monkeypatch, LONG)
    tools.return_value = {"memory", "beta"}
    other = await ask(monkeypatch, "yes please", conversation_id=None)
    command = await ask(monkeypatch, "/imagine a cat")
    assert offered(other[0]) == offered(command[0]) == ["memory", "beta"]


@pytest.mark.asyncio
async def test_a_tool_called_by_name_is_added_last_and_kept(tools, monkeypatch):
    asked = [{"type": "tool_calls", "tool_calls": [call({"input": "x"}, "alpha")]}]
    requests = await ask(monkeypatch, LONG, asked, ANSWER)
    assert offered(requests[0]) == ["memory", "zeta"]
    assert offered(requests[1]) == ["memory", "zeta", "alpha"]
    assert offered((await ask(monkeypatch, "go on"))[0]) == ["memory", "zeta", "alpha"]


def test_tools_that_are_gone_are_not_offered():
    before = ("memory", "zeta", "read_tool_result")
    assert offered_tools.keep({"memory"}, before, {"memory"}, {"memory"}) == ["memory"]
    everything = {"memory", "zeta", "read_tool_result"}
    assert offered_tools.keep({"memory"}, before, everything, {"memory"}) == ["memory", "zeta"]


def test_a_list_that_grew_too_long_starts_again():
    before = ["memory", *(f"tool{n}" for n in range(9))]
    assert offered_tools.keep({"memory"}, before, set(before), {"memory"}) == ["memory"]
    assert offered_tools.keep({"memory"}, before[:9], set(before), {"memory"}) == before[:9]


def test_only_the_latest_chats_are_remembered():
    for number in range(offered_tools._MAX_CHATS + 1):
        offered_tools.remember(number, ["memory"])
    assert offered_tools.earlier("0") == ()
    assert offered_tools.earlier("1") == ("memory",)
    offered_tools.remember(None, ["memory"])
    assert offered_tools.earlier(None) == ()

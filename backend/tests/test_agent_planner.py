"""Requests for several things: the list of steps that the application keeps."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agent import planner, service
from app.agent.base import ToolRegistry, ToolResult
from app.agent.planner import Plan, Step, make_plan, worth_planning
from app.agent.tools.discovery import DiscoverToolsTool
from test_agent_protocol import agent as agent_fixture
from test_agent_protocol import call, run, script

TOOLS = {
    name: SimpleNamespace(description=f"What {name} does.\nMore.")
    for name in ("one", "two", "three")
}


@pytest.fixture
def agent(monkeypatch):
    return agent_fixture.__wrapped__(monkeypatch)


def answer(monkeypatch, content):
    chat = AsyncMock(return_value={"message": {"content": content}})
    monkeypatch.setattr(planner.providers, "chat_once", chat)
    return chat


def steps(*pairs):
    return json.dumps({"steps": [{"task": task, "tool": tool} for task, tool in pairs]})


@pytest.mark.asyncio
async def test_a_plan_names_real_tools_in_order(monkeypatch):
    chat = answer(monkeypatch, steps(("find it", "two"), ("write it", "one"), ("find it", "two")))
    plan, _ = await make_plan("request", {**TOOLS, "discover_tools": None}, "qwen3:4b")
    assert [(step.task, step.tool) for step in plan.steps] == [
        ("find it", "two"),
        ("write it", "one"),
    ]
    sent = chat.await_args
    items = sent.kwargs["format"]["properties"]["steps"]["items"]
    assert items["properties"]["tool"]["enum"] == ["one", "three", "two"]
    assert "- two: What two does." in sent.args[1][0]["content"]
    assert '{"steps"' in sent.args[1][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        steps(("only", "one")),
        steps(),
        steps(("a", "one"), ("b", "made_up")),
        "not json",
        "[]",
        '{"steps": [{"task": 3, "tool": "one"}, {}]}',
        "",
    ],
)
async def test_one_step_or_a_bad_plan_is_no_plan(monkeypatch, content):
    answer(monkeypatch, content)
    assert (await make_plan("request", TOOLS, "qwen3:4b"))[0] is None


@pytest.mark.asyncio
async def test_a_failed_call_is_no_plan(monkeypatch):
    monkeypatch.setattr(planner.providers, "chat_once", AsyncMock(side_effect=OSError("down")))
    assert (await make_plan("request", TOOLS, "qwen3:4b"))[0] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("alone", [False, True])
async def test_a_plan_in_another_form_is_read(monkeypatch, alone):
    given = steps(("a", "one"), ("b [x]", "two"))
    if alone:
        given = json.dumps(json.loads(given)["steps"])
    fenced = f"Here:\n```json\n{given}\n```\nThat is {{all}}."
    answer(monkeypatch, fenced)
    plan, said = await make_plan("request", TOOLS, "qwen3:4b")
    assert len(plan.steps) == 2 and said == fenced


def test_steps_are_ticked_by_results_and_failed_ones_wait():
    plan = Plan([Step("a", "one"), Step("b", "two"), Step("c", "one"), Step("d", "three")])
    assert plan.next_tools(TOOLS) == ["one", "two", "three"]
    plan.record("one", True)
    plan.record("two", False)
    plan.record("other", True)
    assert [step.status for step in plan.steps] == ["done", "failed", "to do", "to do"]
    assert plan.next_tools(TOOLS) == ["one", "three", "two"]
    assert "2. [failed] b (two)" in plan.message()["content"]
    for tool in ("one", "two", "three"):
        plan.record(tool, True)
    assert not plan.left and "Every step has run" in plan.message()["content"]


def test_short_messages_are_not_planned():
    assert not worth_planning("Merci beaucoup, c'est parfait !")
    assert worth_planning("ابحث عن أسعار الذهب اليوم واكتب تقريرا عنها")


LONG = "Do the first thing, then the second one, then the third one, please."


@pytest.fixture
def three(agent, monkeypatch):
    registry = ToolRegistry()
    registry.register(DiscoverToolsTool())
    for name in ("first", "second", "third", "fourth", "fifth"):
        tool = type(agent)()
        tool.name = name
        tool.executed = agent.executed
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools", "first"})
    monkeypatch.setattr(service.settings, "AGENT_PLANNER", True)
    return agent


def use(name):
    return [{"tool_calls": [call({"input": name}, name=name)], "done": True}]


def say(text):
    return [{"content": text, "done": True}]


def offered(request):
    return {schema["function"]["name"] for schema in request["tools"]} - {"discover_tools"}


def progress(request):
    return [
        m["content"] for m in request["messages"] if "APPLICATION PROGRESS LIST" in m["content"]
    ]


@pytest.mark.asyncio
async def test_the_next_tools_are_loaded_together_and_progress_is_shown(three, monkeypatch):
    names = ["first", "second", "third", "fourth", "fifth"]
    answer(monkeypatch, steps(*((f"do {name}", name) for name in names)))
    captured = script(monkeypatch, [*map(use, names), say("Done")])
    events = await run([{"role": "user", "content": LONG}])
    assert events[-1]["event"] == "done"
    assert three.executed == [{"input": name} for name in names]
    assert [offered(request) for request in captured] == [
        {"first"},
        {"first", "second", "third", "fourth"},
        {"first", "second", "third", "fourth"},
        {"first", "second", "third", "fourth"},
        {"first", "fifth"},
        {"first", "fifth"},
    ]
    lists = [progress(request) for request in captured]
    assert [len(shown) for shown in lists] == [0, 1, 1, 1, 1, 1]
    assert "2. [to do] do second" in lists[1][0] and "1. [done] do first" in lists[1][0]
    assert "Every step has run" in lists[-1][0]


@pytest.mark.asyncio
async def test_an_early_answer_is_reminded_once(three, monkeypatch):
    answer(monkeypatch, steps(("do first", "first"), ("do second", "second")))
    captured = script(monkeypatch, [use("first"), say("All done."), say("Sorry."), say("unused")])
    events = await run([{"role": "user", "content": LONG}])
    assert events[-1]["event"] == "done" and len(captured) == 3
    assert "- do second (second)" in captured[2]["messages"][-2]["content"] or any(
        "- do second (second)" in message["content"] for message in captured[2]["messages"]
    )


@pytest.mark.asyncio
async def test_a_failed_step_does_not_hold_back_the_answer(three, monkeypatch):
    async def fail(self, **_):
        return ToolResult(success=False, output="Not available")

    tool = service.get_tool_registry().get("first")
    monkeypatch.setattr(tool, "execute", fail.__get__(tool))
    answer(monkeypatch, steps(("do first", "first"), ("do second", "second")))
    captured = script(monkeypatch, [use("first"), use("second"), say("Here it is."), say("unused")])
    events = await run([{"role": "user", "content": LONG}])
    assert events[-1]["event"] == "done" and len(captured) == 3
    assert "1. [failed] do first" in progress(captured[2])[0]
    assert "Every step has run" in progress(captured[2])[0]


@pytest.mark.asyncio
async def test_a_question_waits_for_the_user(three, monkeypatch):
    answer(monkeypatch, steps(("do first", "first"), ("do second", "second")))
    captured = script(monkeypatch, [say("Which one do you mean?"), say("unused")])
    await run([{"role": "user", "content": LONG}])
    assert len(captured) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["off", "short", "small talk"])
async def test_no_plan_is_asked_for(three, monkeypatch, why):
    chat = answer(monkeypatch, steps(("a", "first"), ("b", "second")))
    if why == "off":
        monkeypatch.setattr(service.settings, "AGENT_PLANNER", False)
    if why == "small talk":
        monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools"})
    captured = script(monkeypatch, [say("Hello")])
    await run([{"role": "user", "content": "Hi" if why == "short" else LONG}])
    chat.assert_not_awaited()
    assert not progress(captured[0])

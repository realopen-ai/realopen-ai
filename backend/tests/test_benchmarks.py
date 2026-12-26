"""Benchmark harness tests: synthetic traces and a scripted model only."""

import asyncio
import json

import pytest

from app.agent.base import get_tool_registry
from app.agent.tools import quizzes
from app.config import settings as environment_settings
from app.db.session import async_session_factory
from app.services.inference import providers
from benchmarks import environment
from benchmarks.__main__ import main, parse, select
from benchmarks.cases import Case, load_cases
from benchmarks.evaluator import evaluate, first_call_valid
from benchmarks.mocks import build_registry
from benchmarks.report import render, summarize
from benchmarks.runner import DatabaseBlocked, block_database, run_case, run_suite


def case(**values):
    return Case.model_validate(
        {
            "id": "sample",
            "name": "Sample",
            "category": "test",
            "message": "Hello",
            "expect": {},
            **values,
        }
    )


def call(name, status="completed", arguments=None, invalid=False):
    return {
        "name": name,
        "origin": "model",
        "arguments": arguments or {},
        "execution_status": status,
        "validation": {"status": "reported_validation_error" if invalid else "not_observed"},
    }


def trace(*rounds, status="completed", answer="Done.", reason=None):
    return {
        "rounds": [{"tool_calls": list(calls), "parse_diagnostics": []} for calls in rounds],
        "outcome": {
            "status": status,
            "termination_reason": reason,
            "final_assistant_response": answer,
        },
    }


def failed(expect, recorded, **values):
    result = evaluate(case(expect=expect, **values), recorded)
    return {check["kind"] for check in result["checks"] if not check["passed"]}


QUIZ = {"required_tools": ["create_quiz"]}


@pytest.mark.parametrize(
    ("expect", "recorded", "kinds"),
    [
        (QUIZ, trace([call("create_quiz")], []), set()),
        (QUIZ, trace([]), {"selection"}),
        (QUIZ, trace([call("create_quiz", "failed", invalid=True)], []), {"execution"}),
        ({"allowed_tools": []}, trace([]), set()),
        ({"allowed_tools": []}, trace([call("use_websearch")], []), {"selection"}),
        # Loading a schema is not an action, but it still costs a round.
        ({"allowed_tools": []}, trace([call("discover_tools")], []), set()),
        ({"max_rounds": 1}, trace([call("discover_tools")], []), {"rounds"}),
        ({}, trace([], answer="  "), {"completion"}),
        ({}, trace([], status="max_rounds_reached"), {"completion"}),
        ({"answer": {"contains": ["Okafor"]}}, trace([], answer="ines okafor won"), set()),
        ({"answer": {"contains": ["Okafor"]}}, trace([], answer="No idea"), {"answer"}),
        ({"answer": {"matches": "404|not found"}}, trace([], answer="Got a 404"), set()),
        ({"answer": {"max_chars": 3}}, trace([], answer="Long"), {"answer"}),
    ],
)
def test_evaluator_outcomes(expect, recorded, kinds):
    assert failed(expect, recorded) == kinds


@pytest.mark.parametrize(
    ("check", "path", "value", "arguments", "passes"),
    [
        ("length", "questions", 10, {"questions": [{}] * 10}, True),
        ("length", "questions", 10, {"questions": [{}] * 12}, False),
        ("length", "questions", 10, {}, False),
        ("min_length", "code", 1, {"code": "print(1)"}, True),
        ("equals", "count", 10, {"count": 10}, True),
        ("equals", "count", 1, {"count": True}, False),
        ("equals", "a.0.b", "x", {"a": [{"b": "x"}]}, True),
        ("contains", "brief", "rent", {"brief": "Rent 1185"}, True),
        ("contains", "brief", "rent", {"brief": None}, False),
        ("contains", "brief", "1185", {"brief": "Rent ($1,185)"}, True),
        ("contains", "brief", "1185", {"brief": "Rent 1,1850"}, False),
    ],
)
def test_evaluator_argument_checks(check, path, value, arguments, passes):
    expect = {
        **QUIZ,
        "arguments": [{"tool": "create_quiz", "path": path, "check": check, "value": value}],
    }
    kinds = failed(expect, trace([call("create_quiz", arguments=arguments)], []))
    assert kinds == (set() if passes else {"arguments"})


def test_evaluator_uses_normalized_arguments_of_the_last_success():
    encoded = {**call("create_quiz", arguments={"questions": "[1]"})}
    encoded["effective_arguments"] = {"questions": [1]}
    rejected = call("create_quiz", "failed", {"questions": [1, 2]}, invalid=True)
    expect = {
        **QUIZ,
        "arguments": [{"tool": "create_quiz", "path": "questions", "check": "length", "value": 1}],
        "max_calls": {"create_quiz": 1},
    }
    # A rejected attempt is a repair, not a repeated action.
    assert failed(expect, trace([rejected], [encoded], [])) == set()
    assert failed(expect, trace([encoded], [encoded], [])) == {"repeats"}


def test_evaluator_checks_order_and_ignores_extra_steps():
    expect = {
        "required_tools": ["use_websearch", "use_report_gen"],
        "order": ["use_websearch", "use_report_gen"],
    }
    search, fetch, report = map(call, ("use_websearch", "use_webfetch", "use_report_gen"))
    assert failed(expect, trace([search], [fetch], [report], [])) == set()
    assert failed(expect, trace([report], [search], [])) == {"order"}


def test_evaluator_accepts_a_tool_scripted_to_fail():
    expect = {"required_tools": ["use_webfetch"]}
    tools = {"use_webfetch": [{"success": False, "output": "404"}]}
    recorded = trace([call("use_webfetch", "failed")], [])
    assert failed(expect, recorded, tools=tools) == set()
    assert failed(expect, recorded) == {"execution"}
    # Only the schema was loaded, then the model answered anyway.
    assert failed(expect, trace([call("use_webfetch", "deferred")], []), tools=tools) == {
        "execution"
    }


def test_first_call_validity():
    valid, invalid = call("create_quiz"), call("create_quiz", "failed", invalid=True)
    assert first_call_valid(trace([])) is None
    assert first_call_valid(trace([call("discover_tools")], [])) is None
    assert first_call_valid(trace([call("create_quiz", "deferred")], [valid])) is True
    assert first_call_valid(trace([invalid], [valid])) is False
    assert first_call_valid(trace([call("made_up", "unavailable")])) is False
    # An execution failure is not the model's argument mistake.
    assert first_call_valid(trace([call("use_webfetch", "failed")])) is True

    malformed = trace([], [valid])
    malformed["rounds"][0]["parse_diagnostics"] = [{"status": "invalid_json"}]
    assert first_call_valid(malformed) is False
    for message, expected in (
        ("failed to parse tool call", False),
        ("does not support tools", True),
    ):
        retried = trace([valid])
        retried["rounds"][0]["model_attempts"] = [{"error": {"message": message}}]
        assert first_call_valid(retried) is expected


def test_summary_uses_only_applicable_scored_runs():
    def run(status, first=None, kinds=()):
        return {
            "case": "sample",
            "status": status,
            "seconds": 2.0,
            "rounds": 1,
            "first_call_valid": first,
            "checks": [
                {"kind": kind, "name": kind, "passed": ok, "detail": ""} for kind, ok in kinds
            ],
        }

    runs = [
        run("passed", True, [("arguments", True)]),
        run("failed", False, [("arguments", False)]),
        run("passed"),
        run("timeout"),
        {**run("error"), "error": "provider connection error"},
    ]
    summary = summarize(runs)
    assert summary["errors"] == 1
    assert summary["metrics"]["task_success"] == {"passed": 2, "total": 4, "rate": 0.5}
    assert summary["metrics"]["correct_arguments"]["total"] == 2
    assert summary["metrics"]["first_call_valid"] == {"passed": 1, "total": 2, "rate": 0.5}
    assert summary["metrics"]["tool_order"]["rate"] is None
    text = render({"model": "m", "profile": "p", "summary": summary, "runs": runs})
    assert "2/5  sample" in text and "n/a" in text and "not scored" in text


@pytest.mark.parametrize(
    ("answer", "passes"),
    [
        ("The sum is 824,693.", True),
        ("The primes run from 2 to 3,571 and sum to **824693**.", True),
        ("The sum is 220,849. The tool showed 824693, which looks wrong.", False),
        ("It is 1,824,693, not 824,693.", False),
    ],
)
def test_calculation_case_rejects_a_contradicting_answer(answer, passes):
    item = next(c for c in load_cases() if c.id == "code_exec_calculation")
    result = evaluate(item, trace([call("use_code_exec")], [], answer=answer))
    assert all(check["passed"] for check in result["checks"]) is passes


@pytest.mark.asyncio
async def test_rescore_applies_current_checks_to_saved_traces(monkeypatch, tmp_path, capsys):
    greeting = next(c for c in load_cases() if c.id == "greeting")
    script(monkeypatch, "Hello!")
    runs = await run_suite([greeting], "qwen3:4b", tmp_path / "traces")
    stale = {**runs[0], "status": "failed", "checks": []}
    report = {"model": "m", "profile": "p", "versions": {"tools": "t"}, "runs": [stale]}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert main(["rescore", str(tmp_path)]) == 0
    saved = json.loads(path.read_text())
    assert saved["runs"][0]["status"] == "passed"
    assert saved["runs"][0]["seconds"] == runs[0]["seconds"]
    assert saved["versions"]["tools"] == "t"
    assert "1/1  greeting" in capsys.readouterr().out

    path.write_text(json.dumps({**report, "runs": [{**stale, "case": "simple_explanation"}]}))
    with pytest.raises(SystemExit, match="run it again"):
        main(["rescore", str(tmp_path)])


# ── Cases ──


def test_bundled_cases_reference_real_tools():
    cases = load_cases()
    assert len(cases) >= 10
    for item in cases:
        build_registry(item)
        assert all(
            tool in {t.name for t in get_tool_registry().all_tools()}
            for tool in item.expect.allowed_tools or []
        )


def test_case_format_rejects_mistakes(tmp_path):
    with pytest.raises(ValueError, match="required_tools"):
        case(expect={"max_calls": {"create_quiz": 1}})
    with pytest.raises(ValueError, match="must be allowed"):
        case(expect={**QUIZ, "allowed_tools": []})
    with pytest.raises(ValueError, match="Extra inputs"):
        case(expect={"max_round": 1})
    with pytest.raises(ValueError, match="unknown tools"):
        build_registry(case(expect={"required_tools": ["use_quiz"]}))
    item = {"id": "same", "name": "Same", "message": "Hi", "expect": {}}
    (tmp_path / "one.json").write_text(json.dumps([item, item]))
    with pytest.raises(ValueError, match="unique"):
        load_cases(tmp_path)


def test_command_line_selection():
    cases = load_cases()
    assert [c.id for c in select(cases, ["greeting"], None)] == ["greeting"]
    assert {c.category for c in select(cases, None, ["recovery"])} == {"recovery"}
    with pytest.raises(SystemExit, match="Unknown case: nope"):
        select(cases, ["nope"], None)
    assert parse(["run"]).think is None
    assert parse(["run", "--no-think"]).think is False
    with pytest.raises(SystemExit):
        parse(["run", "--repeat", "0"])


def test_profile_comes_from_the_root_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("HARDWARE_PROFILE", raising=False)
    env = tmp_path / ".env"
    assert environment.configured_profile(env) is None
    env.write_text("SECRET=x\nHARDWARE_PROFILE='apple_medium'\n")
    assert environment.configured_profile(env) == "apple_medium"


def test_prepare_refuses_a_loaded_application(tmp_path):
    with pytest.raises(RuntimeError, match="before importing the app"):
        environment.prepare("cpu_small", "http://localhost", tmp_path)


# ── Runner, through the production loop ──


def script(monkeypatch, *rounds):
    requests = []

    async def stream(model, messages, **kwargs):
        requests.append(kwargs)
        reply = rounds[len(requests) - 1]
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            yield {"content": reply, "done": True}
        else:
            name, arguments = reply
            yield {
                "tool_calls": [{"id": "1", "function": {"name": name, "arguments": arguments}}],
                "done": True,
            }

    monkeypatch.setattr(providers, "stream_chat", stream)
    return requests


def questions(count):
    return [
        {
            "type": "multiple_choice",
            "prompt": f"Question {n}?",
            "options": ["One", "Two", "Three", "Four"],
            "correct_option": 0,
            "explanation": "Because.",
        }
        for n in range(count)
    ]


QUIZ_CASE = {
    "message": "Create a quiz with 2 questions about rain",
    "expect": {
        **QUIZ,
        "arguments": [{"tool": "create_quiz", "path": "questions", "check": "length", "value": 2}],
    },
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "count", "status"),
    [
        (QUIZ_CASE["message"], 2, "passed"),
        # One too many is left out when the request says how many.
        (QUIZ_CASE["message"], 3, "passed"),
        ("Create a short quiz about rain", 3, "failed"),
    ],
)
async def test_runner_scores_a_real_quiz_call(monkeypatch, tmp_path, message, count, status):
    save = quizzes.save_quiz
    requests = script(
        monkeypatch, ("create_quiz", {"title": "Rain", "questions": questions(count)}), "Saved."
    )
    quiz_case = case(**{**QUIZ_CASE, "message": message})
    runs = await run_suite([quiz_case], "qwen3:4b", tmp_path, seed=7)
    assert runs[0]["status"] == status, runs[0]
    assert runs[0]["tool_calls"] == ["create_quiz:completed"]
    assert {request["options"]["seed"] for request in requests} == {7}
    # The trace is kept, and the patches are gone.
    assert list(tmp_path.glob("*.jsonl"))
    assert quizzes.save_quiz is save


@pytest.mark.asyncio
async def test_runner_applies_the_quiz_tools_own_validation(monkeypatch, tmp_path):
    invalid = questions(2)
    invalid[0]["correct_option"] = 3
    invalid[0]["options"] = ["One", "Two"]
    script(
        monkeypatch,
        ("create_quiz", {"title": "Rain", "questions": invalid}),
        json.dumps({"title": "Rain", "questions": questions(2)}),
        "Saved.",
    )
    run = await run_case(case(**QUIZ_CASE), "qwen3:4b", tmp_path)
    assert run["first_call_valid"] is False
    assert run["tool_calls"][0] == "create_quiz:failed"


DECK = """# Trees
Shade for cities
---
# What helps
- Shade: cools streets
- Water: cools air
---
# Numbers
- **25°C** cooler at most
- **40%** canopy works best"""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expected", "status"),
    [
        ({"slides": 3, "contains": ["40%"], "min_layouts": 2}, "passed"),
        ({"slides": 6}, "failed"),
        ({"contains": ["example.org"]}, "failed"),
        ({"min_layouts": 3}, "failed"),
    ],
)
async def test_runner_checks_the_written_presentation(
    monkeypatch, tmp_path, expected, status
):
    requests = []

    async def write(_model, messages, **kwargs):
        requests.append((messages, kwargs))
        return {"message": {"content": DECK}}

    monkeypatch.setattr(providers, "chat_once", write)
    monkeypatch.setattr(environment_settings, "REALOPEN_DATA_DIR", str(tmp_path / "data"))
    script(monkeypatch, ("use_pptx_gen", {"topic": "Trees"}), "Ready.")
    sample = case(
        message="Make a presentation about trees",
        expect={"required_tools": ["use_pptx_gen"], "deck": expected},
    )
    (run,) = await run_suite([sample], "qwen3:4b", tmp_path, seed=7)
    assert run["status"] == status, run
    assert run["deck"].startswith("# Trees")
    ((messages, kwargs),) = requests
    assert "Make a presentation about trees" in messages[-1]["content"]
    assert kwargs["options"]["seed"] == 7


@pytest.mark.asyncio
async def test_runner_plays_canned_responses_in_order(monkeypatch, tmp_path):
    search = ("use_websearch", {"query": "halden"})
    script(monkeypatch, search, search, "Okafor won.")
    result = {"title": "Final", "url": "https://example.org", "snippet": "Okafor won"}
    run = await run_case(
        case(
            message="Search the web for the winner",
            tools={
                "use_websearch": [{"success": False, "output": "Timed out"}, {"results": [result]}]
            },
            expect={"required_tools": ["use_websearch"], "answer": {"contains": ["Okafor"]}},
        ),
        "qwen3:4b",
        tmp_path,
    )
    assert run["status"] == "passed", run
    assert run["tool_calls"] == ["use_websearch:failed", "use_websearch:completed"]


@pytest.mark.asyncio
async def test_runner_continues_after_errors_and_timeouts(monkeypatch, tmp_path):
    import httpx

    script(monkeypatch, httpx.ConnectError("refused"), "Hello!")
    runs = await run_suite([case(), case(id="second")], "qwen3:4b", tmp_path)
    assert [run["status"] for run in runs] == ["error", "passed"]

    async def hang(*args, **kwargs):
        await asyncio.sleep(60)
        yield {}

    monkeypatch.setattr(providers, "stream_chat", hang)
    assert (await run_case(case(timeout=0.2), "qwen3:4b", tmp_path))["status"] == "timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize("bundled", load_cases(), ids=lambda bundled: bundled.id)
async def test_bundled_cases_need_no_database(monkeypatch, tmp_path, bundled):
    script(monkeypatch, *["Here is my answer."] * 20)
    run = await run_case(bundled, "qwen3:4b", tmp_path)
    assert run["status"] != "error", run["error"]


@pytest.mark.asyncio
async def test_running_out_of_context_is_a_scored_failure(monkeypatch, tmp_path):
    script(monkeypatch, "unused")
    run = await run_case(case(message="word " * 40000), "qwen3:4b", tmp_path)
    assert run["status"] == "failed"
    details = [check["detail"] for check in run["checks"] if not check["passed"]]
    assert any("context budget" in detail for detail in details)


@pytest.mark.asyncio
async def test_database_connections_are_refused_and_recorded():
    from sqlalchemy import text

    with block_database() as attempts:
        with pytest.raises(DatabaseBlocked):
            async with async_session_factory() as db:
                await db.execute(text("SELECT 1"))
    assert attempts

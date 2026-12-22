"""Deterministic checks over agent traces. No model is involved."""

import re

EVALUATOR_VERSION = "2"
# Loading schemas and paging results are bookkeeping, not actions.
BOOKKEEPING = {"discover_tools", "read_tool_result"}
# Running out of context is the agent's failure, so it is scored.
PROVIDER_FAILURES = ("provider connection error", "provider error:")


def model_calls(trace):
    return [
        call
        for round_ in trace["rounds"]
        for call in round_["tool_calls"]
        if call.get("origin", "model") == "model"
    ]


def is_invalid(call):
    return (
        call["execution_status"] == "unavailable"
        or call["validation"]["status"] == "reported_validation_error"
    )


def first_call_valid(trace):
    """Whether the first attempted action was valid; None when none was attempted."""
    for round_ in trace["rounds"]:
        # A provider rejection or unparseable text never becomes a tool call.
        # A model without native tool support is not a malformed call.
        native_failure = any(
            attempt.get("error") and "support" not in str(attempt["error"].get("message"))
            for attempt in round_.get("model_attempts", [])
        )
        malformed = any(
            item["status"] == "invalid_json" and not item.get("represented_by_call")
            for item in round_["parse_diagnostics"]
        )
        if native_failure or malformed:
            return False
        for call in round_["tool_calls"]:
            if call["name"] in BOOKKEEPING or call["execution_status"] == "deferred":
                continue
            return not is_invalid(call)
    return None


def lookup(arguments, path):
    value = arguments
    for part in path.split("."):
        if isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    return value


def argument_passes(value, check, expected):
    if check == "equals":
        return type(value) is type(expected) and value == expected
    if check == "contains":
        # "$1,185" holds the number 1185.
        return isinstance(value, str) and any(
            str(expected).casefold() in text.casefold()
            for text in (value, re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", value))
        )
    if not isinstance(value, (str, list)):
        return False
    return len(value) == expected if check == "length" else len(value) >= expected


def slide_layouts(source):
    """The distinct content layouts of a deck, and its number of slides."""
    # Imported late: the environment must be prepared before the app loads.
    from app.services.artifacts.pptx_render import _labelled
    from app.services.artifacts.pptx_slides import _parse_slides

    slides = _parse_slides(source)
    layouts = set()
    for slide in slides[1:]:
        for name in ("columns", "tables", "code", "figures"):
            if getattr(slide, name):
                layouts.add(name)
                break
        else:
            if slide.bullets:
                labelled = 2 <= len(slide.bullets) <= 6 and all(map(_labelled, slide.bullets))
                layouts.add("cards" if labelled else "points")
    return layouts, len(slides)


def evaluate(case, trace, deck=None):
    """Return named assertion results and separate efficiency numbers."""
    expect = case.expect
    calls = [c for c in model_calls(trace) if c["name"] not in BOOKKEEPING]
    # Deferred calls only load a schema; the model has to call the tool again.
    attempted = [c for c in calls if c["execution_status"] != "deferred"]
    completed = [c for c in attempted if c["execution_status"] == "completed"]
    done = [c["name"] for c in completed]
    outcome = trace["outcome"]
    answer = (outcome.get("final_assistant_response") or "").strip()
    checks = []

    def check(kind, name, passed, detail=""):
        checks.append(
            {
                "kind": kind,
                "name": name,
                "passed": bool(passed),
                "detail": "" if passed else detail,
            }
        )

    for tool in expect.required_tools:
        names = [c["name"] for c in calls]
        check("selection", f"calls {tool}", tool in names, f"called {names or 'no tools'}")
        if tool not in names:
            continue
        # A deferred call only loads the schema. Answering after that without
        # calling again means the tool never ran.
        ran = [c["name"] for c in attempted]
        can_succeed = tool not in case.tools or any(r.success for r in case.tools[tool])
        if tool not in ran:
            check("execution", f"runs {tool}", False, "only its schema was loaded")
        elif can_succeed:
            check("execution", f"{tool} succeeds", tool in done, "no successful call")
    if expect.allowed_tools is not None:
        extra = sorted({c["name"] for c in calls} - set(expect.allowed_tools))
        check("selection", "no unneeded tools", not extra, f"called {extra}")

    for item in expect.arguments:
        name = f"{item.tool}.{item.path} {item.check} {item.value!r}"
        matching = [c for c in completed if c["name"] == item.tool]
        if not matching:
            check("arguments", name, False, "no successful call")
            continue
        arguments = matching[-1].get("effective_arguments") or matching[-1]["arguments"]
        value = lookup(arguments, item.path)
        shown = f"length {len(value)}" if isinstance(value, list) else repr(value)[:200]
        check(
            "arguments",
            name,
            argument_passes(value, item.check, item.value),
            f"got {shown}",
        )

    if expect.order:
        position = 0
        for tool in done:
            if position < len(expect.order) and tool == expect.order[position]:
                position += 1
        check(
            "order",
            " → ".join(expect.order),
            position == len(expect.order),
            f"completed {done or 'no tools'}",
        )

    for tool, limit in expect.max_calls.items():
        # Rejected calls are repairs, already counted by first-call validity.
        count = sum(c["name"] == tool and not is_invalid(c) for c in attempted)
        check("repeats", f"{tool} at most {limit}×", count <= limit, f"called {count}×")

    check(
        "completion",
        "agent finishes",
        outcome["status"] == "completed",
        f"{outcome['status']}: {outcome.get('termination_reason')}",
    )
    check("completion", "gives an answer", answer, "empty response")
    for text in expect.answer.contains:
        check("answer", f"mentions {text!r}", text.casefold() in answer.casefold(), answer[:200])
    if expect.answer.matches:
        check(
            "answer",
            f"matches /{expect.answer.matches}/",
            re.search(expect.answer.matches, answer, re.I),
            answer[:200],
        )
    if expect.answer.excludes:
        found = re.search(expect.answer.excludes, answer, re.I)
        check("answer", "no contradicting answer", not found, found and found[0])
    if expect.answer.max_chars is not None:
        check(
            "answer",
            f"at most {expect.answer.max_chars} characters",
            len(answer) <= expect.answer.max_chars,
            f"{len(answer)} characters",
        )
    if expect.deck and deck is None:
        check("deck", "writes a presentation", False, "no deck was saved")
    elif expect.deck:
        layouts, slides = slide_layouts(deck)
        if expect.deck.slides is not None:
            name = f"deck has {expect.deck.slides} slides"
            check("deck", name, slides == expect.deck.slides, f"{slides} slides")
        for text in expect.deck.contains:
            check("deck", f"deck mentions {text!r}", text.casefold() in deck.casefold(), "missing")
        check(
            "deck",
            f"at least {expect.deck.min_layouts} layouts",
            len(layouts) >= expect.deck.min_layouts,
            f"only {sorted(layouts)}",
        )
    if expect.max_rounds is not None:
        rounds = len(trace["rounds"])
        check(
            "rounds",
            f"at most {expect.max_rounds} rounds",
            rounds <= expect.max_rounds,
            str(rounds),
        )

    return {
        "checks": checks,
        "first_call_valid": first_call_valid(trace),
        "rounds": len(trace["rounds"]),
        "tool_calls": [f"{c['name']}:{c['execution_status']}" for c in model_calls(trace)],
    }


def score(case, trace, *, deck=None, timed_out=False, error=None):
    """Evaluate one run and separate model failures from infrastructure errors."""
    outcome = trace["outcome"]
    reason = outcome.get("termination_reason") or ""
    result = {
        **evaluate(case, trace, deck),
        "deck": deck,
        "trace_id": trace["trace_id"],
        "answer": outcome.get("final_assistant_response"),
    }
    if not timed_out and outcome["status"] == "failed" and reason.startswith(PROVIDER_FAILURES):
        error = error or reason
    if error:
        return {**result, "status": "error", "error": error}
    if timed_out:
        return {**result, "status": "timeout", "error": f"Timed out after {case.timeout:g}s"}
    passed = all(check["passed"] for check in result["checks"])
    return {**result, "status": "passed" if passed else "failed"}


def rescore(report, traces, cases):
    """Apply the current checks to saved runs. Timeouts and errors stay as recorded."""
    cases = {case.id: case for case in cases}
    runs = []
    for run in report["runs"]:
        case, trace = cases.get(run["case"]), traces.get(run.get("trace_id"))
        if case is None:
            raise ValueError(f"Case {run['case']} no longer exists")
        if run["status"] in {"timeout", "error"}:
            runs.append(run)
        elif trace is None:
            raise ValueError(f"No saved trace for {run['case']}")
        elif trace["request"]["user_message"] != case.message:
            raise ValueError(f"{case.id} now asks something else; run it again")
        else:
            runs.append({**run, **score(case, trace, deck=run.get("deck"))})
    return runs

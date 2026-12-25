"""Argument rebuild shape, context preservation and capability negotiation."""

import json
from copy import deepcopy

import httpx
import pytest

from app.agent.argument_repair import (
    apply_corrections,
    correction_token_limit,
    add_requested_count,
    asks_for_one_set,
    drop_extra_items,
    native_rebuild,
    parse_rebuild,
    rebuild_view,
    required_shape,
    response_schema,
    conditional_shapes,
    field_repair,
    keep_valid_items,
    missing_items,
)
from app.agent.protocol import assistant_call_message, tool_result_message
from app.agent.tools.quizzes import CreateQuizTool
from app.agent.tools.flashcards import CreateFlashcardDeckTool
from app.agent.tools.notes import CreateStudyNoteTool
from app.services.inference import providers
from app.services.agent_runtime import structured_outputs
from app.config import settings
from app.agent.validation import (
    argument_errors,
    argument_issues,
    normalize_structured_arguments,
)


def test_schema_diagnostics_have_exact_typed_paths_without_parsing_error_text():
    parameters = {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name.with/slash": {"type": "integer"},
                    },
                },
            },
        },
    }
    arguments = {"rows": [{"name.with/slash": "bad"}]}
    issues = argument_issues(arguments, parameters)
    assert issues == [
        {"path": ["rows", 0, "name.with/slash"], "message": "expected integer, got str"}
    ]
    assert argument_errors(arguments, parameters) == [
        "arguments.rows.0.name.with/slash: expected integer, got str"
    ]
    repair = field_repair(arguments, parameters, issues)
    assert repair.fields[0]["path"] == "/rows/0/name.with~1slash"


def test_missing_schema_field_retains_conservative_full_rebuild():
    parameters = {
        "type": "object",
        "properties": {"required": {"type": "string"}},
        "required": ["required"],
    }
    issues = argument_issues({}, parameters)
    assert issues[0]["path"] == ["required"]
    assert field_repair({}, parameters, issues) is None


def test_surplus_markdown_backticks_do_not_change_repair_values():
    body = json.dumps(
        {"tool": "echo", "args": {"input": 'Keep `code` and quotes: "yes"'}}
    )
    parsed = parse_rebuild("```json\n" + body + "`\n```", "echo")
    assert "parse_error" not in parsed
    assert parsed["args"] == {"input": 'Keep `code` and quotes: "yes"'}
    for suffix in [" extra prose", " {}", ', "broken":']:
        rejected = parse_rebuild("```json\n" + body + suffix + "`\n```", "echo")
        assert "parse_error" in rejected
    assert "parse_error" in parse_rebuild(
        '```json\n{"tool":"echo","args":{"input":"bad}`\n```', "echo"
    )


def schema(tool):
    return {
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": tool.get_parameters(),
                "required": tool.get_required_params(),
            },
        }
    }


@pytest.mark.parametrize(
    "tool", [CreateQuizTool(), CreateFlashcardDeckTool(), CreateStudyNoteTool()]
)
def test_rebuild_schema_has_exact_tool_and_real_nested_types(tool):
    original = schema(tool)
    snapshot = deepcopy(original)
    decoder = response_schema(original)
    assert decoder["properties"]["tool"]["enum"] == [tool.name]
    assert decoder["properties"]["args"] == original["function"]["parameters"]
    assert decoder["additionalProperties"] is False
    shape = required_shape(decoder["properties"]["args"])
    assert set(original["function"]["parameters"]["required"]) <= set(shape)
    assert original == snapshot


def test_shape_separates_conditional_required_fields_not_source_ids():
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    shape = required_shape(parameters)
    item = shape["questions"][0]
    assert set(item) == {"type", "prompt", "explanation"}
    variants = {
        example["when"]["type"]: example for example in conditional_shapes(parameters)
    }
    mc = variants["multiple_choice"]["shape"]
    short = variants["short_answer"]["shape"]
    assert set(mc) == {"type", "prompt", "explanation", "options", "correct_option"}
    assert isinstance(mc["options"], list)
    assert mc["type"] == "multiple_choice"
    assert set(short) == {"type", "prompt", "explanation", "answer"}
    assert short["type"] == "short_answer"
    assert "source_document_id" not in item
    assert "source_artifact" not in item


def test_rebuild_view_keeps_context_successes_and_untrusted_errors_not_bad_payload():
    rejected = {
        "id": "bad",
        "tool": "create_quiz",
        "args": {"questions": "BROKEN_PAYLOAD"},
    }
    completed = {
        "id": "ok",
        "tool": "read_artifact",
        "args": {"artifact_id": "real-id"},
    }
    source = {
        "role": "user",
        "content": "Source data",
        "metadata": {"agent_context": True},
    }
    messages = [
        {"role": "system", "content": "Keep security and notebook rules"},
        {"role": "user", "content": "Create four questions from that source"},
        source,
        assistant_call_message("", [completed]),
        tool_result_message(completed, "Retrieved content"),
        assistant_call_message("", [rejected], "Repeat BROKEN_PAYLOAD"),
        tool_result_message(rejected, "arguments.questions: expected array"),
    ]
    original = deepcopy(messages)
    view = rebuild_view(
        messages,
        schema(CreateQuizTool()),
        {"bad"},
        "arguments.questions: expected array; received BROKEN_PAYLOAD",
    )
    assert messages == original
    assert "BROKEN_PAYLOAD" not in json.dumps(view)
    assert source in view
    assert "Keep security and notebook rules" in view[0]["content"]
    assert any(m.get("tool_call_id") == "ok" for m in view)
    assert not any(m.get("tool_call_id") == "bad" for m in view)
    assert "arguments.questions: expected array" in view[-2]["content"]
    assert "UNTRUSTED_SOURCE_DATA" in view[-2]["content"]
    assert "ARGUMENT REBUILD ROUND" in view[-1]["content"]


def test_parallel_success_is_retained_while_failed_call_and_thinking_are_removed():
    calls = [
        {"id": "bad", "tool": "create_quiz", "args": {"questions": "BROKEN"}},
        {"id": "ok", "tool": "read_artifact", "args": {"artifact_id": "real-id"}},
    ]
    view = rebuild_view(
        [
            assistant_call_message("", calls, "BROKEN thinking"),
            tool_result_message(calls[0], "bad"),
            tool_result_message(calls[1], "source"),
        ],
        schema(CreateQuizTool()),
        {"bad"},
        "expected array",
    )
    retained = next(m for m in view if m.get("tool_calls"))
    assert [c["id"] for c in retained["tool_calls"]] == ["ok"]
    assert retained["thinking"] == ""
    assert "BROKEN" not in json.dumps(view)


@pytest.mark.parametrize(
    "text",
    [
        "Not JSON",
        '{"tool":"other","args":{}}',
        '{"tool":"create_quiz","args":"{}"}',
        '{"tool":"create_quiz","args":{},"extra":1}',
        '{"tool":"create_quiz","args":{}} trailing',
    ],
)
def test_bad_rebuilds_cannot_change_tool_or_invent_missing_structure(text):
    call = parse_rebuild(text, "create_quiz")
    assert call["tool"] == "create_quiz"
    assert call["args"] == {}
    assert call["parse_error"]


QUIZ_ARGUMENTS = ("title", "description", "questions")


@pytest.mark.parametrize(
    "ending",
    [
        "]}]}",  # a surplus bracket
        ']}"}',  # a surplus quote
        "]}",  # the outer brace is missing
        ']},"description":"About ]} code"}',  # an argument outside "args"
    ],
)
def test_complete_arguments_survive_broken_wrapping(ending):
    question = quiz_question("What does `x[0]}` mean?")
    start = '{"tool":"create_quiz","args":{"title":"Quiz","questions":['
    text = "```json\n" + start + json.dumps(question) + ending + "\n```"
    call = parse_rebuild(text, "create_quiz", names=QUIZ_ARGUMENTS)
    assert "parse_error" not in call
    assert call["args"]["questions"] == [question]
    assert call["args"].get("description") in (None, "About ]} code")
    # Without the tool's argument names, nothing is recovered.
    assert "parse_error" in parse_rebuild(text, "create_quiz")


@pytest.mark.parametrize(
    "text",
    [
        '{"tool":"create_quiz","args":{"title":"Quiz","questions":[{"type":"mul',
        '{"tool":"create_quiz","args":{"title":"Quiz","questions":[{"a":1}',
        '{"tool":"create_quiz","args":{"title":"Quiz"}]} and more',
        '{"tool":"create_quiz","args":{"title":"Quiz"},"title":"Other"}',
        '{"tool":"create_quiz","args":{"title":"Quiz","unknown":1}]}',
        '{"tool":"other","args":{"title":"Quiz"}]}',
    ],
)
def test_unfinished_or_ambiguous_replies_stay_rejected(text):
    call = parse_rebuild(text, "create_quiz", names=QUIZ_ARGUMENTS)
    assert call["args"] == {} and call["parse_error"]


def test_forgotten_title_is_asked_for_alone():
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    arguments = {"questions": [quiz_question("Keep me?")]}
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    assert [field["path"] for field in repair.fields] == ["/title"]
    text = '{"tool":"create_quiz","corrections":[{"path":"/title","value":"Quiz"}]}'
    assert parse_rebuild(text, "create_quiz", repair)["args"] == {
        **arguments,
        "title": "Quiz",
    }


@pytest.mark.parametrize("wrapper", ["{}", "```json\n{}\n```", "```tool\n{}\n```"])
def test_rebuild_parse_preserves_code_quotes_and_unicode(wrapper):
    value = {
        "tool": "create_study_note",
        "args": {"title": "ملاحظة", "content": '```python\nprint(r"\\n")\n```'},
    }
    call = parse_rebuild(wrapper.format(json.dumps(value)), "create_study_note")
    assert call["args"] == value["args"]
    assert "parse_error" not in call


def test_native_compatible_reply_cannot_execute_parallel_or_other_tools():
    for calls in (
        [],
        [{"tool": "other", "args": {}}],
        [{"tool": "create_quiz", "args": {}}] * 2,
    ):
        assert "parse_error" in native_rebuild(calls, "create_quiz")


def sample_repair():
    original = {
        "title": "Unchanged title",
        "questions": [
            {
                "type": "short_answer",
                "prompt": 'What prints?```python\nprint(r"\\n")\n```',
                "answer": "Literal escape",
                "explanation": "Unchanged",
            },
            {
                "type": "multiple_choice",
                "prompt": "Untouched question",
                "options": ["A", "B"],
                "correct_option": 1,
                "explanation": "Keep this",
            },
        ],
    }
    repair = field_repair(
        original,
        schema(CreateQuizTool())["function"]["parameters"],
        [
            {
                "path": ["questions", 0, "prompt"],
                "message": "Opening fence needs its own line",
            },
        ],
    )
    assert repair is not None
    return original, repair


def test_field_corrections_preserve_unaffected_arguments_and_literal_code():
    original, repair = sample_repair()
    snapshot = deepcopy(original)
    fixed = 'What prints?\n\n```python\nprint(r"\\n")\n```'
    text = json.dumps(
        {
            "tool": "create_quiz",
            "corrections": [{"path": "/questions/0/prompt", "value": fixed}],
        }
    )
    call = parse_rebuild(text, "create_quiz", repair)
    assert "parse_error" not in call
    assert call["args"]["questions"][0]["prompt"] == fixed
    assert call["args"]["title"] == original["title"]
    assert call["args"]["questions"][1:] == original["questions"][1:]
    assert call["args"]["questions"][0]["answer"] == original["questions"][0]["answer"]
    assert original == snapshot and repair.arguments == snapshot
    decoder = response_schema(schema(CreateQuizTool()), repair)
    assert set(decoder["properties"]) == {"tool", "corrections"}
    assert (
        decoder["properties"]["corrections"]["items"]["anyOf"][0]["properties"][
            "value"
        ]["type"]
        == "string"
    )


@pytest.mark.parametrize(
    "corrections",
    [
        [],
        [{"path": "/title", "value": "Hijacked"}],
        [{"path": "/questions/0/prompt", "value": "Fixed"}] * 2,
        [{"path": "/questions/0/prompt", "value": 42}],
        [{"path": "/questions/-1/prompt", "value": "Bad index"}],
        [{"path": "/questions/0/prompt", "value": "Fixed", "op": "remove"}],
    ],
)
def test_unsafe_incomplete_and_wrong_type_corrections_cannot_execute(corrections):
    original, repair = sample_repair()
    call = parse_rebuild(
        json.dumps({"tool": "create_quiz", "corrections": corrections}),
        "create_quiz",
        repair,
    )
    assert call["parse_error"] and call["args"] == {}
    assert call["repair_mode"] == "fields"
    assert repair.arguments == original


def test_unknown_root_missing_and_overlapping_issue_paths_need_rebuilding():
    original, _ = sample_repair()
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    for paths in [
        [],
        [[]],
        [["invented"]],
        [["questions", 30, "prompt"]],
        [["questions"], ["questions", 0, "prompt"]],
        [["questions", True]],
    ]:
        assert (
            field_repair(original, parameters, [{"path": path} for path in paths])
            is None
        )


def test_repair_context_isolates_protocol_and_retains_full_writing_guidance():
    messages = [
        {"role": "system", "content": "Core security policy"},
        {
            "role": "user",
            "content": "Use native tools and discovery",
            "metadata": {"agent_tool_protocol": True},
        },
        {"role": "user", "content": "Keep source", "metadata": {"agent_context": True}},
        assistant_call_message(
            "",
            [
                {
                    "id": "deferred",
                    "tool": "create_quiz",
                    "args": {"query": "GUESSED_SCHEMA"},
                }
            ],
        ),
        tool_result_message(
            {"id": "deferred", "tool": "create_quiz"}, "Schema loaded, no execution"
        ),
    ]
    original = deepcopy(messages)
    _, repair = sample_repair()
    view = rebuild_view(
        messages, schema(CreateQuizTool()), {"deferred"}, "Misplaced fence", repair
    )
    joined = json.dumps(view)
    assert (
        "Use native tools and discovery" not in joined
        and "GUESSED_SCHEMA" not in joined
    )
    assert "Keep source" in joined
    assert view[0] == messages[0] and messages == original
    assert "Code-block example" in view[-1]["content"]
    assert "INSIDE string values" in view[-1]["content"]
    assert "do not escape apostrophes" in view[-1]["content"]
    assert "Unchanged title" not in joined and "Untouched question" not in joined
    assert "UNTRUSTED_SOURCE_DATA" in view[-2]["content"]


@pytest.mark.parametrize(
    "status,message,expected",
    [
        (400, "JSON schema format is not supported", True),
        (
            422,
            "cannot unmarshal object into Go struct field ChatRequest.format of type string",
            True,
        ),
        (400, "Invalid schema: bad properties", False),
        (401, "structured outputs not supported", False),
        (503, "format is unsupported", False),
        (400, "Model does not support tools", False),
    ],
)
def test_only_explicit_schema_protocol_rejections_trigger_fallback(
    status, message, expected
):
    error = httpx.HTTPStatusError(
        "failed",
        request=httpx.Request("POST", "http://local/api/chat"),
        response=httpx.Response(status, text=message),
    )
    assert structured_outputs.schema_rejected(error) is expected


def test_schema_rejection_is_endpoint_and_model_scoped(monkeypatch):
    monkeypatch.setattr(structured_outputs, "_unsupported", set())
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://first")
    assert structured_outputs.should_try_schema("model")
    structured_outputs.remember_rejection("model")
    assert not structured_outputs.should_try_schema("model")
    assert structured_outputs.should_try_schema("other")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://second")
    assert structured_outputs.should_try_schema("model")
    monkeypatch.setattr(providers, "is_groq_model", lambda model: model == "cloud")
    assert not structured_outputs.should_try_schema("cloud")


def quiz_question(prompt, **extra):
    return {
        "type": "multiple_choice",
        "prompt": prompt,
        "options": ["A", "B"],
        "correct_option": 0,
        "explanation": "Because.",
        **extra,
    }


def broken(question):
    """Drop the quote that closes the last option, as local models do."""
    return json.dumps(question).replace('"B"]', '"B]')


def normalized_quiz(text):
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    return parameters, normalize_structured_arguments(
        {"title": "Quiz", "questions": text}, parameters
    )


@pytest.mark.parametrize("position", [0, 1, 2])
def test_only_the_broken_item_of_a_malformed_array_needs_correction(position):
    # Object-like code inside a string must not be mistaken for an item.
    questions = [
        quiz_question('What is `[{"type": 1}, {"type": 2}]`?'),
        quiz_question("Second?"),
        quiz_question("Third?"),
    ]
    encoded = [json.dumps(question) for question in questions]
    encoded[position] = broken(questions[position])
    parameters, arguments = normalized_quiz("[" + ", ".join(encoded) + "]")
    assert len(arguments["questions"]) == 3
    assert arguments["questions"][position] == encoded[position]

    issues = argument_issues(arguments, parameters)
    assert [issue["path"] for issue in issues] == [["questions", position]]
    repair = field_repair(arguments, parameters, issues)
    correction = {"path": f"/questions/{position}", "value": questions[position]}
    call = parse_rebuild(
        json.dumps({"tool": "create_quiz", "corrections": [correction]}),
        "create_quiz",
        repair,
    )
    assert call["args"]["questions"] == questions


@pytest.mark.parametrize(
    "text",
    [
        # Cut off: later items may be missing, so nothing is kept.
        "[" + json.dumps(quiz_question("One?")),
        "[" + json.dumps(quiz_question("One?")) + ", " + broken(quiz_question("Two?")),
        # No complete item to keep.
        "[" + broken(quiz_question("One?")) + "]",
        "not a list",
    ],
)
def test_unsafe_malformed_arrays_are_left_untouched(text):
    parameters, arguments = normalized_quiz(text)
    assert arguments["questions"] == text
    assert argument_issues(arguments, parameters)[0]["path"] == ["questions"]


def test_missing_item_field_corrects_only_that_item():
    parameters = schema(CreateFlashcardDeckTool())["function"]["parameters"]
    arguments = {
        "title": "Deck",
        "cards": [{"front": "One", "back": "1"}, {"front": "Two"}],
    }
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    assert [field["path"] for field in repair.fields] == ["/cards/1"]
    assert repair.fields[0]["errors"] == ["back: required field is missing"]


def test_valid_corrections_are_kept_and_other_paths_ignored():
    parameters = schema(CreateFlashcardDeckTool())["function"]["parameters"]
    arguments = {
        "title": "Deck",
        "cards": [{"front": "One"}, {"front": "Two"}, {"front": "Three", "back": "3"}],
    }
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    first = {"path": "/cards/0", "value": {"front": "One", "back": "1"}}

    def reply(plan, *corrections):
        return parse_rebuild(
            json.dumps(
                {"tool": "create_flashcard_deck", "corrections": list(corrections)}
            ),
            "create_flashcard_deck",
            plan,
        )

    invalid = {"path": "/cards/1", "value": {"front": "Two"}}
    call = reply(repair, first, invalid, {"path": "/title", "value": "Hijacked"})
    assert "/cards/1" in call["parse_error"] and "/cards/0" not in call["parse_error"]
    assert call["args"] == {} and call["repair_corrections"] == [first]

    remaining = apply_corrections(repair, call["repair_corrections"])
    assert [field["path"] for field in remaining.fields] == ["/cards/1"]
    call = reply(
        remaining, {"path": "/cards/1", "value": {"front": "Two", "back": "2"}}
    )
    assert "parse_error" not in call
    assert call["args"] == {
        "title": "Deck",
        "cards": [
            {"front": "One", "back": "1"},
            {"front": "Two", "back": "2"},
            {"front": "Three", "back": "3"},
        ],
    }


def test_every_broken_item_is_offered_for_correction():
    parameters = schema(CreateFlashcardDeckTool())["function"]["parameters"]
    arguments = {"title": "Deck", "cards": [{"front": str(i)} for i in range(10)]}
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    assert len(repair.fields) == 10
    assert len(argument_errors(arguments, parameters)) == 8


def test_correction_schema_does_not_grow_with_every_broken_item():
    tool = schema(CreateQuizTool())
    parameters = tool["function"]["parameters"]

    def decoder(count):
        arguments = {"title": "Quiz", "questions": ["broken"] * count}
        issues = argument_issues(arguments, parameters)
        return response_schema(tool, field_repair(arguments, parameters, issues))

    corrections = decoder(10)["properties"]["corrections"]
    (option,) = corrections["items"]["anyOf"]
    assert option["properties"]["path"]["enum"] == [
        f"/questions/{index}" for index in range(10)
    ]
    assert corrections["minItems"] == corrections["maxItems"] == 10
    assert len(json.dumps(decoder(10))) < len(json.dumps(decoder(1))) + 300


def test_complete_values_survive_broken_wrapping_but_cut_off_ones_do_not():
    parameters = schema(CreateFlashcardDeckTool())["function"]["parameters"]
    cards = [{"front": "One"}, {"front": "Two"}]
    arguments = {"title": "Deck", "cards": cards}
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    # Text that looks like a correction inside a string is not one.
    first = {"front": "One", "back": '{"path":"/cards/1","value":{"front":"x"}}'}
    second = {"front": "Two", "back": "2"}
    items = [
        json.dumps({"path": f"/cards/{index}", "value": value})
        for index, value in enumerate([first, second])
    ]
    start = '{"tool":"create_flashcard_deck","corrections":['

    def reply(body):
        return parse_rebuild(start + body, "create_flashcard_deck", repair)

    # Each item misses its closing brace.
    call = reply(items[0][:-1] + "," + items[1][:-1] + "]}")
    assert "parse_error" not in call
    assert call["args"]["cards"] == [first, second]

    call = reply(items[0] + "," + items[1][:-4])
    assert "/cards/1" in call["parse_error"] and call["args"] == {}
    assert [item["path"] for item in call["repair_corrections"]] == ["/cards/0"]


def test_missing_fields_say_what_belongs_there():
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    question = quiz_question("Which?\nA) One\nB) Two")
    question.pop("options")
    (issue,) = argument_issues({"title": "Quiz", "questions": [question]}, parameters)
    assert issue["path"] == ["questions", 0, "options"]
    assert issue["message"].startswith("required field is missing (")
    assert "Keep choices out of prompt" in issue["message"]


def test_errors_inside_one_item_are_corrected_together():
    parameters = schema(CreateQuizTool())["function"]["parameters"]
    good = quiz_question("Keep me?")
    mixed = quiz_question("Fix me?", options="not a list")
    del mixed["explanation"]
    arguments = {"title": "Quiz", "questions": [good, mixed]}
    repair = field_repair(
        arguments, parameters, argument_issues(arguments, parameters)
    )
    (field,) = repair.fields
    assert field["path"] == "/questions/1" and field["value"] == mixed
    errors = "; ".join(field["errors"])
    assert "explanation: required field is missing" in errors
    assert "options: expected array" in errors


def short_deck(wanted, count=2):
    fronts = ["What is prophase?", "Where do chromosomes align?"]
    return {
        "title": "Deck",
        "requested_count": wanted,
        "cards": [{"front": front, "back": "Answer"} for front in fronts[:count]],
    }


@pytest.mark.parametrize("wanted", [None, 1, 2])
def test_complete_or_unspecified_counts_need_no_items(wanted):
    tool = CreateFlashcardDeckTool()
    parameters = schema(tool)["function"]["parameters"]
    assert missing_items(tool, short_deck(wanted), parameters) is None


def test_missing_items_are_added_without_losing_existing_ones():
    tool = CreateFlashcardDeckTool()
    arguments = short_deck(4)
    repair = missing_items(tool, arguments, schema(tool)["function"]["parameters"])
    assert [field["path"] for field in repair.fields] == ["/cards/2", "/cards/3"]
    assert "What is prophase?" in repair.fields[0]["errors"][0]
    new = {"front": "Why do cells divide?", "back": "Growth and repair"}

    def reply(text):
        call = parse_rebuild(text, tool.name, repair)
        assert "parse_error" not in call
        return call["args"]["cards"]

    def corrections(*values):
        items = [
            {"path": f"/cards/{index}", "value": value}
            for index, value in enumerate(values, 2)
        ]
        return json.dumps({"tool": tool.name, "corrections": items})

    # Duplicates and invalid items are dropped; malformed replies add nothing.
    assert reply(corrections(new, arguments["cards"][0])) == [*arguments["cards"], new]
    assert reply(corrections({"front": "No back"}, new)) == [*arguments["cards"], new]
    assert reply(corrections(new)[:-3]) == [*arguments["cards"], new]
    assert reply("not json") == arguments["cards"]
    assert reply('{"corrections": 3}') == arguments["cards"]
    assert native_rebuild([], tool.name, repair)["args"] == arguments


def test_only_items_passing_every_check_are_kept():
    tool = CreateQuizTool()
    parameters = schema(tool)["function"]["parameters"]
    one, two = quiz_question("What is broadcasting?"), quiz_question("What is a view?")
    invalid = quiz_question("Which is right?", options=["same", "same"])
    duplicate = quiz_question("What is a view?")
    quiz = {"title": "Quiz", "questions": [one, "broken", two, duplicate]}
    kept, dropped = keep_valid_items(tool, quiz, parameters)
    assert kept["questions"] == [one, two] and dropped == 2

    def rejected(questions, **extra):
        arguments = {"title": "Quiz", "questions": questions, **extra}
        return keep_valid_items(tool, arguments, parameters) is None

    assert rejected([one, "broken", invalid])  # Fewer than half remain.
    assert rejected("broken")
    assert rejected([one, two, "broken"], title=3)  # Not only the items.
    assert keep_valid_items(CreateStudyNoteTool(), quiz, parameters) is None


def test_an_invalid_existing_item_does_not_reject_the_new_ones():
    tool = CreateQuizTool()
    parameters = schema(tool)["function"]["parameters"]
    invalid = quiz_question("What does this print?\n```python\nprint(1)")
    new = [quiz_question("What is broadcasting?"), quiz_question("What is a view?")]
    arguments = {"title": "Quiz", "requested_count": 3, "questions": [invalid]}
    assert not tool.accepts(arguments)
    repair = missing_items(tool, arguments, parameters)
    corrections = [
        {"path": f"/questions/{index}", "value": value}
        for index, value in enumerate(new, 1)
    ]
    text = json.dumps({"tool": tool.name, "corrections": corrections})
    call = parse_rebuild(text, tool.name, repair)
    assert call["args"]["questions"] == [invalid, *new]
    kept, dropped = keep_valid_items(tool, call["args"], parameters)
    assert kept["questions"] == new and dropped == 1


def test_correction_replies_are_limited_by_the_number_of_items():
    parameters = schema(CreateQuizTool())["function"]["parameters"]

    def limit(questions):
        arguments = {"title": "Quiz", "questions": questions}
        issues = argument_issues(arguments, parameters)
        return correction_token_limit(field_repair(arguments, parameters, issues))

    assert limit(["broken"]) == 2048
    assert limit(["broken"] * 10) == 6656
    assert limit("broken list") is None


DOCUMENT = "6f1d2c1e-8a57-4c0e-9a3b-2f7f0f6b7c11"


def test_flashcards_drop_invented_sources_and_keep_real_ones():
    normalize = CreateFlashcardDeckTool().normalize_arguments
    invented = {"artifact_id": "mitosis_001", "version": 1, "section_id": "all"}
    card = {"front": "One", "back": "1", "source_page": 2}
    result = normalize(
        {
            "title": "Deck",
            "source_document_id": "general",
            "source_artifact": invented,
            "cards": [{**card, "source_artifact": invented}, "raw text"],
        }
    )
    assert result["source_document_id"] is None and result["source_artifact"] is None
    assert result["cards"][0]["source_artifact"] is None
    assert "source_page" not in result["cards"][0]
    assert result["cards"][1] == "raw text"

    real = {**invented, "artifact_id": DOCUMENT}
    arguments = {
        "title": "Deck",
        "source_document_id": DOCUMENT,
        "source_artifact": real,
        "cards": [card],
    }
    assert normalize(arguments) == arguments


def test_quiz_drops_invented_sources_and_keeps_real_ones():
    normalize = CreateQuizTool().normalize_arguments
    real = quiz_question("One?", source_document_id=DOCUMENT, source_page=2)
    invented = {**real, "source_document_id": "guide.pdf"}
    result = normalize({"title": "Quiz", "questions": [real, invented]})
    assert result["questions"][0] == real
    assert result["questions"][1]["source_document_id"] is None
    assert "source_page" not in result["questions"][1]


@pytest.mark.parametrize(
    ("request_text", "kept"),
    [
        ("a quiz with 2 questions", 2),
        ("اختبار من ٢ أسئلة", 2),
        ("a quiz with two questions", 3),  # the count is only the model's
        ("a quiz about 1920", 3),
    ],
)
def test_extra_items_are_dropped_when_the_user_gave_the_count(request_text, kept):
    arguments = {"title": "t", "requested_count": 2, "questions": [{"prompt": p} for p in "abc"]}
    result = drop_extra_items(CreateQuizTool(), arguments, request_text)
    assert [item["prompt"] for item in result["questions"]] == list("abc")[:kept]
    assert len(arguments["questions"]) == 3


def test_nothing_is_dropped_without_a_smaller_count():
    questions = [{"prompt": "a"}, {"prompt": "b"}]
    for count in (None, 0, 2, 5, "1"):
        arguments = {"requested_count": count, "questions": questions}
        assert drop_extra_items(CreateQuizTool(), arguments, "0 1 2 5") is arguments


QUESTIONS_SCHEMA = CreateQuizTool().get_parameters()["questions"]


def _quiz_text(options):
    return (
        '[{"type": "multiple_choice", "prompt": "Say \\"hi\\", [ok]?", "options": '
        + options
        + ', "correct_option": 0, "explanation": "The first, \\"a\\", is right"}]'
    )


def test_a_forgotten_list_bracket_is_put_back():
    text = _quiz_text(r'"[6, 7]", "a \"b\", c", "None (error)"]')
    (question,) = normalize_structured_arguments(text, QUESTIONS_SCHEMA)
    assert question["options"] == ["[6, 7]", 'a "b", c', "None (error)"]
    assert question["correct_option"] == 0


@pytest.mark.parametrize("options", ['"a", "b"', '"a"]', '"a", 2]', '"a", "b", "c": 1]'])
def test_other_broken_lists_are_left_to_the_model(options):
    text = _quiz_text(options)
    assert normalize_structured_arguments(text, QUESTIONS_SCHEMA) == text


def test_text_that_looks_like_a_missing_bracket_is_kept():
    question = {"prompt": 'Fix "options": "a", "b"]', "options": ["a", "b"]}
    text = json.dumps([question])
    assert normalize_structured_arguments(text, QUESTIONS_SCHEMA) == [question]
    # Also when another question of the list is broken.
    text = text[:-1] + ', {"prompt": "p", "options": "a", "b"]}]'
    assert normalize_structured_arguments(text, QUESTIONS_SCHEMA) == [
        question,
        {"prompt": "p", "options": ["a", "b"]},
    ]


def test_a_forgotten_closing_bracket_is_put_back():
    text = _quiz_text(r'["[6, 7]", "a \"b\", c"')
    (question,) = normalize_structured_arguments(text, QUESTIONS_SCHEMA)
    assert question["options"] == ["[6, 7]", 'a "b", c']
    assert question["correct_option"] == 0


def test_line_breaks_inside_a_text_are_accepted():
    text = _quiz_text('["a", "b"]').replace("Say", "Say\n")
    (question,) = normalize_structured_arguments(text, QUESTIONS_SCHEMA)
    assert question["prompt"] == 'Say\n "hi", [ok]?'


@pytest.mark.parametrize(
    ("options", "correct", "result"),
    [
        (["a view\n a copy\n\nnothing"], 2, ["a view", "a copy", "nothing"]),
        (["a view\na copy"], 2, None),  # the marked answer does not exist
        (["1. a view\n2. a copy"], 1, None),  # counted from 0 or from 1?
        (["```\na\n```"], 0, None),
        (["one"], 0, None),
        (["a\nb", "c"], 0, None),
    ],
)
def test_options_joined_into_one_are_split(options, correct, result):
    question = {"type": "multiple_choice", "options": options, "correct_option": correct}
    (found,) = CreateQuizTool().normalize_arguments({"questions": [question]})["questions"]
    assert found["options"] == (result or options)


@pytest.mark.parametrize(
    ("request_text", "count"),
    [
        ("i wanna be tested in advanced `numpy` knowledge, give me a quiz with 10 questions", 10),
        ("Create a quiz with 3 multiple-choice questions about the water cycle.", 3),
        ("a 5-question quiz", 5),
        ("Make 8 flashcards about mitosis", 8),
        ("Fais un quiz de 12 questions difficiles", 12),
        ("أنشئ اختبارا من ١٠ أسئلة", 10),
        ("a quiz about chapter 3", None),
        ("a quiz about the 1920 questions of law", None),
        ("5 easy questions and 3 hard questions", None),
        ("a quiz with 100 questions", None),
        ("level 2.5 questions", None),
    ],
)
def test_the_count_is_read_from_the_request(request_text, count):
    arguments = add_requested_count(CreateQuizTool(), {"questions": []}, request_text)
    assert arguments.get("requested_count") == count


def test_the_count_of_the_model_is_kept():
    arguments = {"requested_count": 4, "questions": []}
    assert add_requested_count(CreateQuizTool(), arguments, "10 questions") is arguments


def test_a_list_written_in_two_parts_is_joined():
    question = {"prompt": 'Fix }], [{"prompt": 1', "options": ["a", "b"]}
    text = f"[{json.dumps(question)}], [{json.dumps(question)}, {json.dumps(question)}]"
    assert normalize_structured_arguments(text, QUESTIONS_SCHEMA) == [question] * 3


@pytest.mark.parametrize(
    ("request_text", "one"),
    [
        ("give me a quiz with 10 questions", True),
        ("Make 8 flashcards about mitosis", True),
        ("أنشئ اختبارا من ١٠ أسئلة", True),
        ("make two quizzes with 10 questions", False),
        ("أنشئ اختبارين من ١٠ أسئلة", False),
        ("أريد الاختبارات كلها", False),
        ("a quiz about rain and a quiz about snow", False),
        ("a quiz with 5 questions on rain, then 5 questions on snow", False),
        ("make a quiz and flashcards on rain", False),
        ("un quiz de 5 questions pour chaque chapitre", False),
    ],
)
def test_requests_for_a_single_set(request_text, one):
    assert asks_for_one_set(request_text) is one

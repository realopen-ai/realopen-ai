"""Answers that only differ in writing are graded without a model."""

from unittest.mock import AsyncMock

import pytest

from app.learn.quiz_grading import grade, normalized
from app.services.inference import model_prefs, providers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expected,answer",
    [
        ("Paris", " paris. "),
        ("1000", "1,000"),
        ("1 000 000", "1000000"),
        ("0.5", "0,5"),
        ("42", "٤٢"),
        ("`len()`", "len()"),
        ("**Mitochondria**", "mitochondria"),
        ("l’eau", "L'eau"),
        ("كِتَاب", "كتاب"),
    ],
)
async def test_the_same_answer_needs_no_model(monkeypatch, expected, answer):
    async def no_model(*args):
        raise AssertionError("a model was asked")

    monkeypatch.setattr(model_prefs, "resolve_task_model", no_model)
    question = {"id": "a", "type": "short_answer", "prompt": "?", "answer": expected}
    assert (await grade([question], {"a": answer}))["a"] == {
        "correct": True,
        "method": "exact",
        "feedback": "",
    }


@pytest.mark.parametrize(
    "first,second",
    [
        ("5", "-5"),
        ("2", "2.0"),
        ("C", "C++"),
        ("a", "'a'"),
        ("x", "!x"),
        ("ou", "où"),
        ("1,5", "15"),
        ("1,2,3", "123"),
        ("10%", "10"),
        ("[1, 200]", "[1200]"),
        ("1.000", "1000"),
        ("...", ".."),
    ],
)
def test_differences_that_can_matter_are_kept(first, second):
    assert normalized(first) != normalized(second)


def _entry(key, correct="true", feedback='"ok"'):
    return f'{{"id": "{key}", "correct": {correct}, "feedback": {feedback}}}'


@pytest.mark.parametrize(
    "broken",
    [
        _entry("b", feedback="'The response \"CO2\" is right'"),  # quotes that JSON does not know
        '{"id": "b", "correct": false, "feedback": "no"\n "feedback": "yes"}',
        '{"id": "b", "correct": false, "correct": true} x',
        _entry("b", correct='"yes"') + " x",
        _entry("b") + ", " + _entry("b", "false") + " x",
        # A feedback that quotes a grade for another answer grades nothing.
        _entry("b", feedback="'" + _entry("c", "false") + "'") + " x",
    ],
)
@pytest.mark.asyncio
async def test_one_broken_grade_does_not_cost_the_others(monkeypatch, broken):
    reply = f'```json\n{{"grades": [{_entry("a")}, {broken}, {_entry("d", "false")}]}}\n```'
    monkeypatch.setattr(model_prefs, "resolve_task_model", AsyncMock(return_value="local"))
    monkeypatch.setattr(
        providers, "chat_once", AsyncMock(return_value={"message": {"content": reply}})
    )
    questions = [
        {"id": key, "type": "short_answer", "prompt": "Which?", "answer": "one"} for key in "abcd"
    ]
    graded = await grade(questions, dict.fromkeys("abcd", "two"))
    assert {key: item["correct"] for key, item in graded.items()} == {
        "a": True,
        "b": None,
        "c": None,
        "d": False,
    }
    assert graded["b"]["method"] == "needs_review"

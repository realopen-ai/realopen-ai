"""Answers that only differ in writing are graded without a model."""

import pytest

from app.learn.quiz_grading import grade, normalized
from app.services.inference import model_prefs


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

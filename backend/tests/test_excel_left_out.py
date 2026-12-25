"""Items that a template cannot hold are named instead of silently dropped."""

import json

import pytest

from app.services.artifacts import excel_gen
from app.services.artifacts.excel_left_out import left_out, left_out_warning
from app.services.patterns import PATTERN_BUILDERS


def _inventory(count):
    return {"items": [{"name": f"Lamp {n}a", "category": "Home"} for n in range(count)]}


def _missing(pattern, params):
    return left_out(params, PATTERN_BUILDERS[pattern](params))


def test_items_beyond_the_limit_are_named():
    assert _missing("inventory", _inventory(50)) == []
    assert _missing("inventory", _inventory(52)) == ["Lamp 50a", "Lamp 51a"]
    habits = [f"Habit {n}: walk" for n in range(12)]
    assert _missing("habit_tracker", {"habits": habits}) == habits[10:]


def test_long_names_and_changed_punctuation_are_found():
    names = ["Réunion, budget et planning de toute l'équipe pour l'année", 'The "big" sale']
    params = {"tasks": [{"name": name} for name in names]}
    assert (
        left_out(params, {"rows": [["Réunion budget et planning de toute l'éq", "The 'big' sale"]]})
        == []
    )


def test_a_list_that_is_not_shown_at_all_gives_no_warning():
    assert left_out({"emails": ["a@x.org", "b@x.org"], "days": 3}, {"rows": [["A"]]}) == []


def test_the_warning_names_a_few_items():
    assert left_out_warning(["A", "B"]) == ("Not everything fits this template. Left out: A, B.")
    assert left_out_warning(list("ABCDEFG")).endswith("Left out: A, B, C, D, E and 2 more.")


@pytest.mark.asyncio
async def test_the_user_is_told(monkeypatch):
    async def classify(messages, **kwargs):
        return json.dumps({"pattern": "inventory", "params": _inventory(51)})

    monkeypatch.setattr(excel_gen, "_call_llm", classify)
    notes = []
    result = await excel_gen._try_pattern_spec("Make a home inventory", "", notes=notes)
    assert result[1] == "inventory"
    assert notes == ["Not everything fits this template. Left out: Lamp 50a."]


def test_a_large_class_fits():
    students = [{"name": f"Student {n}", "scores": {"Exam": 12}} for n in range(120)]
    params = {"assessments": [{"name": "Exam", "weight": 100}], "students": students}
    assert _missing("gradebook", params) == []

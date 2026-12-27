"""Amounts that are not one number, such as "90 - 120", are never counted as 0 in silence."""

import json

import pytest

from app.services.artifacts import excel_gen
from app.services.artifacts.excel_left_out import add_unread, left_out
from app.services.patterns import PATTERN_BUILDERS

TRIP = {
    "trip_name": "Rome",
    "bookings": [
        {"type": "Hotel", "provider": "Roma Inn", "cost": "4 x 90"},
        {"type": "Ferry", "provider": "Moby", "cost": "90 - 120"},
    ],
    "activities": [{"activity": "Museum", "estimated_cost": "15-20"}],
}


def _reported(pattern, params):
    return add_unread(params, left_out(params, PATTERN_BUILDERS[pattern](params)), pattern)[0]


async def _build(monkeypatch, pattern, params, language):
    async def classify(messages, **kwargs):
        return json.dumps({"pattern": pattern, "params": params})

    monkeypatch.setattr(excel_gen, "_call_llm", classify)
    monkeypatch.setattr(excel_gen, "_shortlist_patterns", lambda brief: [pattern])
    notes = []
    spec, _ = await excel_gen._try_pattern_spec("Budget 5", "", language=language, notes=notes)
    return spec, notes


@pytest.mark.asyncio
async def test_the_chat_and_the_workbook_name_the_amounts(monkeypatch):
    spec, notes = await _build(monkeypatch, "travel_planner", TRIP, "en")
    names = "Moby (90 - 120), Museum (15-20)"
    assert notes == [f"Not everything fits this template. Left out: {names}."]
    assert spec["sheets"][0]["notes"].startswith(
        f"Left out of the calculations, because the value is not a single number: {names}. Fill"
    )
    costs = [row[3] for row in spec["sheets"][2]["tables"][0]["rows"][:2]]
    assert costs == [360, None]  # not free


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language, start, name",
    [
        ("fr", "Non compté", "Solde initial (1000-2000)"),
        ("ar", "لم يُحتسب", "الرصيد الافتتاحي (1000-2000)"),
    ],
)
async def test_the_note_is_in_the_language_of_the_workbook(monkeypatch, language, start, name):
    params = {"opening_balance": "1000-2000", "monthly_income": [{"source": "X", "amount": 5}]}
    spec, _ = await _build(monkeypatch, "cashflow_forecast", params, language)
    note = spec["sheets"][0]["notes"]
    assert note.startswith(start) and name in note


@pytest.mark.asyncio
async def test_readable_numbers_give_no_note(monkeypatch):
    params = {
        "expenses": [
            {"category": "Food", "amount": "1 200,50 €"},
            {"category": "B", "amount": "2 x 5"},
        ]
    }
    spec, notes = await _build(monkeypatch, "budget", params, "en")
    assert notes == [] and "Left out" not in spec["sheets"][0]["notes"]


def test_a_dropped_row_is_named_once_with_its_text():
    params = {
        "expenses": [{"category": "Rent", "amount": 900}, {"category": "Food", "amount": "300-400"}]
    }
    assert _reported("budget", params) == ["Food (300-400)"]


@pytest.mark.parametrize(
    "pattern, params",
    [
        (
            "timesheet",
            {"entries": [{"project": "P", "mon": "7h30", "tue": "8:15", "lundi": "4 h"}]},
        ),
        (
            "gradebook",
            {"assessments": [{"name": "T"}], "students": [{"name": "S", "scores": ["14,5/20"]}]},
        ),
        ("shift_schedule", {"staff": [{"name": "A", "mon": "9-17"}, {"name": "B", "mon": "M"}]}),
        ("workout_log", {"sessions": [{"exercise": "Bench", "sets": 3, "reps": "8-10"}]}),
        ("project_plan", {"tasks": [{"name": "A", "progress": "1/2"}]}),
    ],
)
def test_other_ways_to_write_a_number_are_accepted(pattern, params):
    assert _reported(pattern, params) == []


def test_numbers_in_lists_are_checked():
    params = {
        "questions": [
            {"question": "Happy?", "type": "yesno", "responses": {"Yes": "10-12", "No": 5}}
        ]
    }
    assert _reported("survey_results", params) == ["Happy? (10-12)"]
    params = {"entries": [{"project": "P", "mon": "7-8", "tue": 8}]}
    assert _reported("timesheet", params) == ["P (7-8)"]


def test_the_balance_of_an_unknown_cost_stays_empty():
    vendors = [{"name": "Chef", "cost": "1500 - 2000", "deposit_paid": 300}]
    params = {"event_name": "Party", "event_date": "2027-06-20", "vendors": vendors}
    row = PATTERN_BUILDERS["event_planner"](params)["sheets"][2]["tables"][0]["rows"][0]
    assert row[2] is None
    assert row[4].startswith('=IF(OR($A4="",$C4=""),""')


def test_choices_do_not_name_the_rows():
    trades = [
        {"symbol": "X", "type": kind, "quantity": 5, "price": 10} for kind in ("achat", "buy")
    ]
    params = {"transactions": trades}
    assert left_out(params, PATTERN_BUILDERS["portfolio"](params)) == []

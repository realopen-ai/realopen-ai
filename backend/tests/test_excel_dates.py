"""Dates that a model changes while it copies them out of documents."""

import json

import pytest

from app.services.artifacts import excel_gen
from app.services.artifacts.excel_dates import changed_dates

SOURCE = (
    "Payment due: 3 April 2025. Date : 12/02/2025. Le 6 mai 2025, التاريخ: ١٨/٠١/٢٠٢٥. May 9, 2025"
)


def _spec(*days):
    rows = [[f"INV-{n}", day] for n, day in enumerate(days)]
    return {"sheets": [{"name": "S", "tables": [{"headers": ["No", "Due"], "rows": rows}]}]}


def test_dates_may_be_written_in_another_way():
    days = ("2025-04-03", "12 February 2025", "06/05/2025", "18/01/2025", "2025-05-09", "", None)
    assert changed_dates(_spec(*days), SOURCE) == []


def test_a_changed_date_is_found():
    assert changed_dates(_spec("2025-03-03", "2025-05-06"), SOURCE) == [("Due", "2025-03-03")]


def test_a_schedule_of_the_model_is_left_alone():
    days = ("2025-04-03", "2025-05-03", "2025-06-03", "2025-07-03")
    assert changed_dates(_spec(*days), SOURCE) == []
    assert changed_dates(_spec("2025-03-03"), "no dates here, version 1.2.2025.3") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("corrected", [True, False])
async def test_the_model_corrects_a_date_or_the_user_is_told(monkeypatch, corrected):
    replies = [_spec("2025-03-03", "2025-05-06")] * 2
    if corrected:
        replies[1] = _spec("2025-04-03", "2025-05-06")
    asked = []

    async def reply(messages, **_):
        asked.append(messages[-1]["content"])
        return json.dumps(replies[len(asked) - 1])

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    notes = []
    spec = await excel_gen._generate_workbook_json(
        "due dates", None, evidence=[{"text": SOURCE}], notes=notes
    )
    assert "do not state the date 2025-03-03" in asked[1] and len(asked) == 2
    assert len(spec["sheets"][0]["tables"][0]["rows"]) == 2
    told = ["Check these dates, the documents do not state them: 2025-03-03 (Due)."]
    assert notes == ([] if corrected else told)

"""Workbooks keep to the values that were read out of the documents."""

import json

import pytest

from app.agent.tools.extract_fields import _report
from app.services.artifacts import excel_gen
from app.services.artifacts.excel_extracted import (
    drop_invented_rates,
    keep_extracted,
    missing_documents,
    read_together,
)
from app.services.documents.fields import Found, Value, with_currency


class _Source:
    def __init__(self, filename):
        self.filename = filename


NAMES = ["Invoice number", "Due date", "Total"]


def _found(number, due, total, line):
    values = [
        [Value(number, 1, f"No {number}")],
        [Value(due, 1, f"Due: {due}")] if due else [],
        [Value(total, 1, line)],
    ]
    return Found(dict(zip(NAMES, values)), 1, 1)


SOURCES = (
    _report(
        NAMES,
        [
            (_Source("one.txt"), _found("A-10", "3 April 2025", "258.60", "Amount due GBP 258.60")),
            (_Source("two.txt"), _found("B-20", "", "5 220,00", "Total 5 220,00 DH")),
        ],
    )
    + "\n\ntwo.txt: Date : 12/02/2025"
)


def _spec(*rows, headers=("Invoice Number", "Due Date", "Total"), total=True):
    table = {"headers": list(headers), "rows": [list(row) for row in rows], "total_row": total}
    return {"sheets": [{"name": "S", "tables": [table]}]}


def _rows(spec):
    return spec["sheets"][0]["tables"][0]["rows"]


@pytest.mark.parametrize(
    "text, line, wanted",
    [
        ("258.60", "Amount due GBP 258.60", "258.60 GBP"),
        ("5 220,00", "Total 5 220,00 DH", "5 220,00 DH"),
        ("1440", "المجموع 1440 درهم", "1440 درهم"),
        ("€5", "Total €5", "€5"),
        ("12", "12 madeleines", "12"),
        ("A-10", "No A-10 EUR", "A-10"),
    ],
)
def test_an_amount_takes_the_currency_next_to_it(text, line, wanted):
    assert with_currency(Value(text, 1, line)) == wanted


def test_a_date_that_was_not_found_is_taken_out_and_currencies_come_back():
    spec = _spec(["A-10", "3 April 2025", 258.6], ["B-20", "12/02/2025", 5220])
    assert keep_extracted(spec, SOURCES) == ["Due Date of two.txt"]
    assert _rows(spec) == [["A-10", "3 April 2025", "258.60 GBP"], ["B-20", None, "5 220,00 DH"]]


def test_what_the_model_works_out_or_corrects_stays():
    rows = [
        ["A-10", "2025-04-03", 300],
        ["B-20", "14 March 2025", "n/a"],
        ["C-30", "12/02/2025", 1],
    ]
    spec = _spec(*rows)
    assert keep_extracted(spec, SOURCES) == []
    assert _rows(spec) == rows
    assert keep_extracted(_spec(*rows), "no extraction") == []


def test_columns_in_another_language_and_missing_totals():
    headers = ("Fichier", "Numéro", "Échéance", "Total TTC")
    rows = [["one.txt", "A-10", "3 April 2025", None], ["two.txt", "B-20", "12/02/2025", None]]
    spec = _spec(*rows, headers=headers)
    spec["sheets"][0]["notes"] = "Converted at 1 GBP = 432 DH."
    assert keep_extracted(spec, SOURCES) == ["Échéance of two.txt"]
    assert _rows(spec) == [
        ["one.txt", "A-10", "3 April 2025", "258.60 GBP"],
        ["two.txt", "B-20", None, "5 220,00 DH"],
    ]
    assert "notes" not in spec["sheets"][0]


@pytest.mark.asyncio
async def test_the_workbook_leaves_it_empty_and_does_not_add_up_two_currencies(monkeypatch):
    async def reply(messages, **_):
        return json.dumps(_spec(["A-10", "3 April 2025", 258.6], ["B-20", "12/02/2025", 5220]))

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    notes = []
    spec = await excel_gen._generate_workbook_json(
        "invoices", None, evidence=[{"text": SOURCES}], notes=notes
    )
    table = spec["sheets"][0]["tables"][0]
    assert [row[1] for row in table["rows"]] == ["3 April 2025", None]
    assert "total_row" not in table  # nothing is left in it
    assert notes == ["Left empty, the documents do not state it: Due Date of two.txt."]


def test_documents_without_a_row_are_named():
    one = _spec(["A-10", "3 April 2025", 258.6])
    assert missing_documents(one, SOURCES) == ["two.txt"]
    assert missing_documents(_spec(["A-10", "", 1], ["B-20", "", 2]), SOURCES) == []
    assert missing_documents(one, "no extraction") == []


@pytest.mark.asyncio
async def test_several_invoices_do_not_become_one_invoice(monkeypatch):
    evidence = [{"text": SOURCES}]
    assert (
        read_together(evidence) and not read_together([{"text": "x"}]) and not read_together(None)
    )

    async def reply(*_, **__):
        raise AssertionError("the invoice layout was offered")

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    monkeypatch.setattr(excel_gen, "_shortlist_patterns", lambda _: ["invoice"])
    assert await excel_gen._try_pattern_spec("4 invoices", None, None, evidence=evidence) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("corrected", [True, False])
async def test_the_model_is_asked_once_for_a_missing_document(monkeypatch, corrected):
    first = ["A-10", "3 April 2025", 258.6]
    replies = [_spec(first), _spec(first, ["B-20", "", 5220]) if corrected else _spec(first)]
    asked = []

    async def reply(messages, **_):
        asked.append(messages[-1]["content"])
        return json.dumps(replies[len(asked) - 1])

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    notes = []
    spec = await excel_gen._generate_workbook_json(
        "invoices", None, evidence=[{"text": SOURCES}], notes=notes
    )
    assert len(asked) == 2 and "two.txt is missing" in asked[1]
    assert len(_rows(spec)) == (2 if corrected else 1)
    assert notes == ([] if corrected else ["Not in the workbook: two.txt."])


@pytest.mark.parametrize("names", [True, False])
def test_a_due_date_copied_into_every_row_is_taken_out(names):
    rows = [["one.txt", "A-10", "3 April 2025", 258.6], ["two.txt", "B-20", "3 April 2025", 5220]]
    headers = ["Document", "Invoice Number", "Due Date", "Total"]
    start = 0 if names else 1
    spec = _spec(*[row[start:] for row in rows], headers=headers[start:])
    assert missing_documents(spec, SOURCES) == []
    assert keep_extracted(spec, SOURCES) == ["Due Date of two.txt"]
    assert [row[-2] for row in _rows(spec)] == ["3 April 2025", None]


def test_brackets_around_a_value_are_removed():
    spec = _spec(["A-10", "3 April 2025", 258.6], ["[B-20]", "", 5220])
    keep_extracted(spec, SOURCES)
    assert [row[0] for row in _rows(spec)] == ["A-10", "B-20"]


def test_a_date_in_another_language_is_the_same_date():
    sources = SOURCES.replace("12/02/2025", "6 mai 2025")
    spec = _spec(["A-10", "3 avril 2025", 258.6], ["B-20", "6 May 2025", 5220])
    assert keep_extracted(spec, sources) == ["Due Date of two.txt"]
    assert _rows(spec)[0][1] == "3 avril 2025"


def _with_rates(rate):
    spec = _spec(["A-10", "3 April 2025", 258.6])
    spec["sheets"][0]["tables"].append(
        {"start_cell": "F1", "headers": ["Currency", "Exchange Rate"], "rows": [["DH", rate]]}
    )
    spec["sheets"][0]["formulas"] = {"G5": "=AVERAGE(G2:G4)", "B9": "=1+1"}
    return spec


@pytest.mark.parametrize("listed", [False, True])
def test_made_up_exchange_rates_are_left_out(listed):
    spec = _with_rates(0.075)
    kept = {"B9": "=1+1"}
    if listed:
        formulas = spec["sheets"][0]["formulas"].items()
        spec["sheets"][0]["formulas"] = [{"cell": cell, "formula": f} for cell, f in formulas]
        kept = [{"cell": "B9", "formula": "=1+1"}]
    assert drop_invented_rates(spec, SOURCES)
    assert len(spec["sheets"][0]["tables"]) == 1
    assert spec["sheets"][0]["formulas"] == kept


def test_exchange_rates_of_the_user_stay():
    spec = _with_rates(0.075)
    assert not drop_invented_rates(spec, f"Use a rate of 0,075.\n{SOURCES}")
    assert not drop_invented_rates(_with_rates(0.075), "no extraction")
    assert len(spec["sheets"][0]["tables"]) == 2

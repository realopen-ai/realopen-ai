"""The report date of a receivables workbook."""

import json

import pytest

from app.services.artifacts import excel_gen


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_text,as_of,expected",
    [
        # Copied from the invoice: a late invoice would look on time.
        ("Track my unpaid invoices: Atlas 1200, due 2026-12-01", "2026-12-01", "=TODAY()"),
        ("Mes factures impayées : Atlas 1200 €, échéance 1er décembre", "2026-12-01", "=TODAY()"),
        ("Unpaid invoices as of December 1: Atlas 1200, due that day", "2026-12-01", "2026-12-01"),
        ("Factures impayées au 1er décembre : Atlas 1200 €", "2026-12-01", "2026-12-01"),
        ("Track my unpaid invoices: Atlas 1200, due 2026-12-01", "2026-12-24", "2026-12-24"),
    ],
)
async def test_a_copied_report_date_becomes_today(monkeypatch, request_text, as_of, expected):
    async def reply(messages, **kwargs):
        invoice = {"customer": "Atlas", "amount": 1200, "due_date": "2026-12-01"}
        params = {"as_of_date": as_of, "invoices": [invoice]}
        return json.dumps({"pattern": "receivables", "params": params})

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    spec, pattern = await excel_gen._try_pattern_spec(request_text, "")
    assert pattern == "receivables"
    assert f'"{expected}"' in json.dumps(spec["sheets"][0], default=str)

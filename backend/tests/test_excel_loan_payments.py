"""Loan schedules with a payment stated in the request."""

import pytest

from app.services.artifacts import excel_gen, excel_recalc
from app.services.artifacts.excel_translate import translate_template
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS

NEVER = "This payment does not cover the interest: the loan is never repaid."
NOT_IN_TIME = "This payment does not repay the loan within the term."


def _spec(payment, language="en", **params):
    params = {"loan_amount": 10000, "annual_rate": 0.12, "term_months": 5, **params}
    spec = PATTERN_BUILDERS["amortization"]({**params, "payment": payment})
    return translate_template(excel_gen._normalize_spec(spec), "amortization", language, params)


@pytest.fixture(autouse=True)
def _calculate(monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)


async def _calculated(tmp_path, spec):
    path = tmp_path / "loan.xlsx"
    excel_gen._build_xlsx(spec, path)
    results = await excel_recalc.calculate(path)
    assert not [cell for cell, value in results.items() if excel_recalc.is_error(value)]
    schedule = spec["sheets"][0]["name"]
    return {cell: value for (sheet, cell), value in results.items() if sheet == schedule}


def test_the_calculated_payment_needs_no_warning():
    blocks = [
        block["cell"] for sheet in _spec(None)["sheets"] for block in sheet.get("text_blocks", [])
    ]
    assert "A6" not in blocks


@pytest.mark.skipif(not libreoffice.is_available(), reason="LibreOffice is not installed")
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payment, warning",
    [(90, NEVER), (100, NEVER), (500, NOT_IN_TIME), (2060, None), (2060.4, None), (4000, None)],
)
async def test_a_payment_that_is_too_low_is_announced(tmp_path, payment, warning):
    cells = await _calculated(tmp_path, _spec(payment))
    assert (cells["A6"] or None) == warning


@pytest.mark.skipif(not libreoffice.is_available(), reason="LibreOffice is not installed")
@pytest.mark.asyncio
async def test_a_higher_payment_stops_when_the_loan_is_repaid(tmp_path):
    cells = await _calculated(tmp_path, _spec(500, loan_amount=1000))
    assert [round(cells[f"B{row}"], 2) for row in range(8, 13)] == [500, 500, 15.25, 0, 0]
    assert round(cells["E12"], 6) == 0
    assert round(cells["C13"], 6) == 1000  # all principal, no more


@pytest.mark.parametrize("language, words", [("fr", "ne couvre pas"), ("ar", "لا يغطي")])
def test_the_warning_is_translated(language, words):
    schedule, summary = _spec(90, language)["sheets"]
    warning = next(b["text"] for b in schedule["text_blocks"] if b["cell"] == "A6")
    assert words in warning and "This payment" not in warning
    assert summary["text_blocks"][0]["text"] == f"='{schedule['name']}'!$A$6"

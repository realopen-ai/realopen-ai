"""Costs written as a multiplication and discounts on one invoice line."""

import pytest

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS, invoice


def lines(items, **params):
    return invoice._coerce_line_items({"items": items, **params}, ("items",), ("description",))


CHAIR = {"description": "Chair", "quantity": 4, "unit_price": 50}


@pytest.mark.parametrize(
    "discount,label,credit",
    [
        ({"discount": "10%"}, "Chair (-10%)", -20),
        ({"discount": "0.5%"}, "Chair (-0.5%)", -1),
        ({"discount": 0.1}, "Chair (-10%)", -20),
        ({"discount_percent": 25}, "Chair (-25%)", -50),
        ({"discount_percent": 1}, "Chair (-1%)", -2),
        ({"discount": 10, "discount_type": "percent"}, "Chair (-10%)", -20),
        ({"discount": 15}, "Chair (-15)", -15),
        ({"discount": -15}, "Chair (-15)", -15),
        ({"discount": 999}, "Chair (-999)", -200),  # never below zero
    ],
)
def test_a_discount_on_one_line_is_taken_off(discount, label, credit):
    assert lines([{**CHAIR, **discount}]) == [("Chair", 4, 50), (label, 1, credit)]


def test_the_discount_of_the_whole_invoice_is_not_taken_twice():
    assert lines([{**CHAIR, "discount": "10%"}], discount="10%") == [("Chair", 4, 50)]


@pytest.mark.parametrize("nothing", [None, 0, "", "0%", "none"])
def test_no_discount_adds_no_line(nothing):
    assert lines([{**CHAIR, "discount": nothing}]) == [("Chair", 4, 50)]


def test_a_line_given_by_its_total_is_already_reduced():
    item = {"description": "Desk", "total": "2 x 90", "discount": "10%"}
    assert lines([item]) == [("Desk", 1, 180)]


async def calculated(pattern, params, path, monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    spec = excel_gen._normalize_spec(PATTERN_BUILDERS[pattern](params))
    excel_gen._build_xlsx(spec, path)
    return list((await excel_recalc.calculate(path)).values())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pattern,params,total",
    [
        # 4 x 50 - 10% + 30 = 210, and 20% tax on it.
        (
            "invoice",
            {
                "items": [
                    {**CHAIR, "discount": "10%"},
                    {"description": "Delivery", "quantity": 1, "unit_price": 30},
                ],
                "tax_rate": 0.2,
            },
            252,
        ),
        (
            "travel_planner",
            {
                "destination": "Fes",
                "bookings": [
                    {"type": "Hotel", "provider": "Riad", "cost": "4 nights x 90 €"},
                    {"type": "Train", "provider": "ONCF", "cost": 57},
                ],
            },
            417,
        ),
        (
            "event_planner",
            {
                "event_name": "Party",
                "event_date": "2027-05-01",
                "vendors": [
                    {"name": "Chairs", "service": "Seats", "cost": "50 x 2.5"},
                    {"name": "Music", "service": "DJ", "cost": 303},
                ],
            },
            428,
        ),
    ],
)
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_the_calculated_total(
    tmp_path, monkeypatch, excel_calculation, pattern, params, total
):
    values = await calculated(
        pattern, params, tmp_path / "book.xlsx", monkeypatch, excel_calculation
    )
    assert any(not isinstance(v, str) and v == pytest.approx(total) for v in values), values

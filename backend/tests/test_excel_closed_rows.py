"""Cancelled and lost rows stay visible but no longer count in the totals."""

import pytest

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS

EVENT = {
    "event_name": "Party",
    "event_date": "2030-06-01",
    "budget_total": 5000,
    "vendors": [
        {"name": "Hall", "cost": 1000, "deposit_paid": 200, "status": "confirmed"},
        {"name": "Band", "cost": 800, "deposit_paid": 100, "status": "canceled"},
    ],
}
DEALS = {
    "deals": [
        {"name": "A", "value": 1000, "probability": 0.5, "stage": "Proposal"},
        {"name": "B", "value": 700, "stage": "Lost", "expected_close": "2020-01-01"},
        {"name": "C", "value": 300, "stage": "Won", "expected_close": "2020-01-01"},
        {"name": "D", "value": 200, "stage": "Lead", "expected_close": "2020-01-01"},
    ]
}
LEAVE = {
    "year": 2030,
    "employees": [{"name": "Sara", "annual_leave_days": 20}],
    "leave_log": [
        {"employee": "Sara", "start": "2030-03-04", "end": "2030-03-06", "status": "Taken"},
        {"employee": "Sara", "start": "2030-05-06", "end": "2030-05-10", "status": "Rejected"},
        {"employee": "Sara", "start": "2030-07-01", "end": "2030-07-02"},
    ],
}
ITEMS = {
    "items": [
        {"name": "Desk", "quantity": 1, "purchase_price": 200, "current_value": 150},
        {"name": "Lamp", "quantity": 1, "min_stock": 2, "purchase_price": 30, "current_value": 20},
        *(
            {
                "name": f"Phone {status}",
                "quantity": 1,
                "min_stock": 1,
                "purchase_price": 900,
                "current_value": 500,
                "status": status,
            }
            for status in ("Sold", "Lost", "Retired")
        ),
    ]
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pattern,params,expected",
    [
        # Cost: 1000 + the lost deposit. Due: only the hall.
        ("event_planner", EVENT, {"Vendors": {"C14": 1100, "D14": 300, "E14": 800, "E5": 0}}),
        # Expected: 500 + 300 + 200. Overdue: only the open deal.
        ("crm_pipeline", DEALS, {"Stages": {"B4": 1000, "B6": 1}, "Pipeline": {"F5": 0}}),
        # Booked 3 + 2, planned 2, remaining 15.
        ("leave_tracker", LEAVE, {"Balances": {"E5": 5, "F5": 3, "G5": 2, "H5": 15}}),
        # Values and gain of the desk and the lamp. Only the lamp is low.
        (
            "inventory",
            ITEMS,
            {"Dashboard": {"B6": 5, "B8": 230, "B9": 170, "B10": -60, "B12": 1, "B18": "Desk"}},
        ),
    ],
)
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_totals(tmp_path, monkeypatch, excel_calculation, pattern, params, expected):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(excel_gen._normalize_spec(PATTERN_BUILDERS[pattern](params)), path)
    results = await excel_recalc.calculate(path)
    for sheet, cells in expected.items():
        assert {cell: results[sheet, cell] for cell in cells} == cells

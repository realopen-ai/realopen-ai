"""Totals of the templates with incomplete or unevenly written requests."""

import pytest

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS
from app.services.patterns.cashflow_forecast import coerce_cashflow_forecast_params

needs_libreoffice = pytest.mark.skipif(
    not libreoffice.is_available(), reason="LibreOffice is not installed"
)


@pytest.fixture(autouse=True)
def _calculate(monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)


async def _calculated(tmp_path, pattern, params):
    path = tmp_path / "book.xlsx"
    spec = excel_gen._normalize_spec(PATTERN_BUILDERS[pattern](params))
    excel_gen._build_xlsx(spec, path)
    results = await excel_recalc.calculate(path)
    assert not [cell for cell, value in results.items() if excel_recalc.is_error(value)]
    return results


# SUMIF ignores capitals, so two rows would each show the sum of both.
@needs_libreoffice
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pattern, params, cell, total",
    [
        (
            "net_worth",
            {
                "assets": [
                    {"category": "Cash", "item": "A", "value": 100},
                    {"category": "cash", "item": "B", "value": 50},
                ]
            },
            ("Breakdown", "B6"),
            150,
        ),
        (
            "expense_report",
            {
                "expenses": [
                    {"category": "Taxi", "amount": 20},
                    {"category": "taxi", "amount": 30},
                ]
            },
            ("Expenses", "B11"),
            50,
        ),
        (
            "price_list",
            {
                "products": [
                    {"name": "A", "category": "Sweet", "price": 3},
                    {"name": "B", "category": "sweet", "price": 4},
                ]
            },
            ("Categories", "D5"),
            7,
        ),
        (
            "receivables",
            {"invoices": [{"customer": "Acme", "amount": 10}, {"customer": "ACME", "amount": 5}]},
            ("Summary", "E14"),
            15,
        ),
    ],
)
async def test_capitals_do_not_double_a_total(tmp_path, pattern, params, cell, total):
    assert (await _calculated(tmp_path, pattern, params))[cell] == total


def test_trades_of_one_symbol_are_one_position():
    trades = [
        {"symbol": symbol, "type": kind, "quantity": quantity, "price": 100}
        for symbol, kind, quantity in (("IAM", "buy", 10), ("iam", "buy", 5), ("Iam", "sell", 3))
    ]
    holdings = PATTERN_BUILDERS["portfolio"]({"transactions": trades})["sheets"][1]
    assert [row[:3] for row in holdings["tables"][0]["rows"]] == [["IAM", "IAM", 12]]


# ── Price list ──


@needs_libreoffice
@pytest.mark.asyncio
async def test_products_without_a_category_are_counted(tmp_path):
    products = [{"name": "Bread", "price": 3}, {"name": "Cake", "category": "Sweet", "price": 10}]
    results = await _calculated(tmp_path, "price_list", {"products": products})
    assert results["Categories", "B4"] == 1
    assert results["Categories", "D6"] == results["Pricing", "E7"] == 13


# ── Inventory ──


@needs_libreoffice
@pytest.mark.asyncio
async def test_an_item_without_a_current_value_is_not_a_loss(tmp_path):
    items = [
        {"name": "Lamp", "quantity": 2, "purchase_price": 20, "current_value": 15},
        {"name": "Sofa", "purchase_price": 1200},
        {"name": "Ring", "current_value": 500},
        {"name": "Bike", "purchase_price": 300, "current_value": 100, "status": "Sold"},
    ]
    results = await _calculated(tmp_path, "inventory", {"items": items})
    assert results["Dashboard", "B8"] == 1240
    assert results["Dashboard", "B9"] == 530
    assert results["Dashboard", "B10"] == -10


# ── Shopping list ──


@needs_libreoffice
@pytest.mark.asyncio
async def test_items_without_a_quantity_are_to_buy(tmp_path):
    items = [
        {"item": "Eggs", "quantity": 6, "have_at_home": 8},
        {"item": "Milk", "quantity": 2},
        {"item": "Bread"},
    ]
    results = await _calculated(tmp_path, "meal_planner", {"shopping_list": items})
    assert results["Shopping List", "B15"] == 2


# ── Gradebook ──


@needs_libreoffice
@pytest.mark.asyncio
async def test_one_category_with_two_spellings_keeps_its_weight(tmp_path):
    params = {
        "assessments": [
            {"name": "T1", "category": "exam", "max_score": 20},
            {"name": "T2", "category": "Exam", "max_score": 10},
        ],
        "students": [{"name": "A", "scores": [10, 10]}],
        "weights": {"Exam": 1},
    }
    assert (await _calculated(tmp_path, "gradebook", params))["Gradebook", "E5"] == 0.75


# ── KPI report ──


def test_small_percentages_are_not_multiplied():
    kpis = [{"name": "Conversion", "target": "0,5 %", "actual": "0.8%", "unit": "percent"}]
    row = PATTERN_BUILDERS["kpi_report"]({"kpis": kpis})["sheets"][0]["tables"][0]["rows"][0]
    assert row[1:3] == [pytest.approx(0.005), pytest.approx(0.008)]


# ── Project plan ──


def test_a_task_at_100_percent_is_completed():
    tasks = [
        {"name": "A", "end_date": "2026-01-01", "progress": 100},
        {"name": "B", "progress": 100, "status": "Blocked"},
        {"name": "C", "progress": 50},
    ]
    plan = PATTERN_BUILDERS["project_plan"]({"tasks": tasks})["sheets"][0]["tables"][0]
    assert [row[7] for row in plan["rows"][:3]] == ["Completed", "Blocked", None]


# ── Cash flow ──


def test_named_months_place_one_off_items():
    extras = [
        {"month": month, "description": "Tax", "amount": 70}
        for month in ("décembre 2026", "March 2027", "February", 2)
    ]
    params = {"start_month": "novembre 2026", "months": 12, "extra_items": extras}
    result = coerce_cashflow_forecast_params(params)
    assert result["start_month"] == (2026, 11)
    assert [item[0] for item in result["extra_items"]] == [2, 5, 4, 2]


def test_forecast_income_can_be_labelled_like_the_expenses():
    from app.services.patterns.cashflow_forecast import coerce_params

    income = [{"category": "Shop sales", "amount": 18500}]
    assert coerce_params({"monthly_income": income})["monthly_income"] == [("Shop sales", 18500.0)]

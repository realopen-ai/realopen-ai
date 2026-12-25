"""Numbers of a request must reach the workbook as they were given."""

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen, excel_recalc
from app.services.artifacts.excel_translate import english_choices, translate_template
from app.services.documents import libreoffice
from app.services.patterns import (
    PATTERN_BUILDERS,
    budget,
    cashflow_forecast,
    expense_split,
    gradebook,
    invoice,
    net_worth,
    payroll,
    receivables,
    sales_tracker,
    subscription_tracker,
    timesheet,
    workout_log,
)
from app.services.patterns.utils import to_number


def test_debts_with_a_minus_sign_are_still_owed():
    params = net_worth.coerce_params(
        {
            "assets": [{"item": "House", "value": 100}, {"item": "Account", "value": -20}],
            "liabilities": [{"item": "Loan", "value": -40}, {"item": "Card", "value": 5}],
        }
    )
    assert [line[2] for line in params["assets"]] == [100, -20]
    assert [line[2] for line in params["liabilities"]] == [40, 5]


def test_a_returned_product_lowers_the_sales():
    sale = {"product": "P", "unit_price": 10}
    params = {"sales": [{**sale, "quantity": quantity} for quantity in (3, -1, 0, None)]}
    sales = sales_tracker.coerce_params(params)["sales"]
    assert [row["quantity"] for row in sales] == [3, -1, 1, 1]


@pytest.mark.parametrize(
    "text,hours",
    [("3h30", 3.5), ("2:30", 2.5), ("4 h", 4), ("7h 45 min", 7.75), ("7,5", 7.5), (6, 6)],
)
def test_hours_are_read_as_written(text, hours):
    params = {"entries": [{"project": "A", "mon": text, "mardi": 2, "الأربعاء": 1}]}
    assert timesheet.coerce_params(params)["entries"][0]["hours"][:3] == [hours, 2, 1]


@pytest.mark.parametrize(
    "sets,reps,expected",
    [(3, "8-10", (3, 8)), (None, [10, 8, 6], (3, 8)), (4, 5, (4, 5)), (2, "12 reps", (2, 12))],
)
def test_repetitions(sets, reps, expected):
    params = {"sessions": [{"exercise": "Squat", "sets": sets, "reps": reps}]}
    (session,) = workout_log.coerce_params(params)["sessions"]
    assert (session["sets"], session["reps"]) == expected


def test_grades_and_weights():
    params = gradebook.coerce_params(
        {
            "assessments": [
                {"name": "Contrôle 1", "category": "Contrôle", "max_score": 20},
                {"name": "Final", "category": "Examen", "max_score": 20},
            ],
            "students": [
                {"name": "A", "scores": ["15/20", 12]},
                {"name": "B", "scores": {"Final": 14, "controle 1": 10}},
            ],
            "weights": {"controle": 40, "Examen": 60},
        }
    )
    assert [student["scores"] for student in params["students"]] == [[15, 12], [10, 14]]
    assert params["weights"] == {"Contrôle": 0.4, "Examen": 0.6}


@pytest.mark.parametrize(
    "extra,paid",
    [
        ({"status": "payée"}, 200),
        ({"paid": True}, 200),
        ({"status": "Paid", "paid_amount": 50}, 50),
        ({"status": "unpaid"}, 0),
        ({}, 0),
    ],
)
def test_paid_invoices(extra, paid):
    params = {"invoices": [{"customer": "A", "amount": 200, **extra}]}
    assert receivables.coerce_params(params)["invoices"][0]["paid_amount"] == paid


def test_daily_pay_is_not_recorded_as_a_monthly_salary():
    employee = {"name": "A", "rate": 300}
    with pytest.raises(ValueError):
        payroll.coerce_params({"employees": [{**employee, "pay_basis": "daily"}]})
    for basis in (None, "monthly"):
        params = payroll.coerce_params({"employees": [{**employee, "pay_basis": basis}]})
        assert params["employees"][0]["pay_basis"] == "monthly"


CYCLES = [
    ("semi-annual", 120, 240),
    ("tous les 6 mois", 120, 240),
    ("bimestriel", 10, 60),
    ("biweekly", 10, 260),
    ("daily", 1, 365),
    ("monthly", 10, 120),
    ("yearly", 90, 90),
]


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
@pytest.mark.parametrize("language", ["en", "fr", "ar"])
async def test_every_billing_cycle_gives_the_right_yearly_cost(
    tmp_path, monkeypatch, excel_calculation, language
):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    entries = [{"name": c, "amount": amount, "cycle": c} for c, amount, _ in CYCLES]
    params = english_choices({"subscriptions": entries})
    spec = excel_gen._normalize_spec(PATTERN_BUILDERS["subscription_tracker"](params))
    spec = translate_template(spec, "subscription_tracker", language, params)
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(spec, path)
    results = await excel_recalc.calculate(path)
    sheet = spec["sheets"][0]["name"]
    for row, (cycle, _, yearly) in enumerate(CYCLES, 4):
        assert results[sheet, f"H{row}"] == pytest.approx(yearly), cycle
        assert results[sheet, f"G{row}"] == pytest.approx(yearly / 12), cycle


def test_usual_cycles_keep_the_simple_formula():
    params = {"subscriptions": [{"name": "A", "amount": 5, "cycle": "weekly"}]}
    sheet = subscription_tracker.build_spec(params)["sheets"][0]
    assert sheet["data_validation"][0]["values"] == list(subscription_tracker.CYCLES)
    assert '"every' not in str(sheet["tables"])


def test_costs_with_a_minus_sign_are_still_costs():
    params = {
        "monthly_income": [{"source": "Sales", "amount": 2000}],
        "monthly_expenses": [{"category": "Rent", "amount": -800}, ["Food", "-1 200,50 €"]],
    }
    forecast = cashflow_forecast.coerce_cashflow_forecast_params(params)
    assert forecast["monthly_expenses"] == [("Rent", 800), ("Food", 1200.5)]
    spec = budget.build_budget_spec({"expenses": params["monthly_expenses"]})
    rows = [row for table in spec["sheets"][0]["tables"] for row in table["rows"]]
    assert [row[:2] for row in rows if row[0] in ("Rent", "Food")] == [
        ["Rent", 800],
        ["Food", 1200.5],
    ]


@pytest.mark.parametrize(
    "month,index,months",
    [(3, 3, 12), (15, 15, 15), ("2027-03", 3, 12), ("2028-02-10", 14, 14), (None, 1, 12)],
)
def test_one_off_items_stay_in_their_month(month, index, months):
    params = {
        "start_month": "2027-01",
        "extra_items": [{"month": month, "description": "Van", "amount": 100}],
    }
    forecast = cashflow_forecast.coerce_cashflow_forecast_params(params)
    assert forecast["extra_items"] == [(index, "Van", 100, "out")]
    assert forecast["months"] == months


def test_everyone_who_shares_a_cost_is_counted():
    expense = {"description": "Taxi", "amount": 60, "paid_by": "zoe"}
    params = {"members": ["Zoé", "Ali"], "expenses": [{**expense, "shares": {"Ali": 1, "Sam": 1}}]}
    split = expense_split.coerce_expense_split_params(params)
    assert split["members"] == ["Zoé", "Ali", "Sam"]
    balances = expense_split.compute_balances(split["members"], split["expenses"])
    assert balances == {"Zoé": 60, "Ali": -30, "Sam": -30}


@pytest.mark.parametrize(
    "text,number",
    [
        ("1.2M", 1_200_000),
        ("1,2 M€", 1_200_000),
        ("3 millions MAD", 3_000_000),
        ("$2 billion", 2_000_000_000),
        ("1,5 milliard", 1_500_000_000),
        ("3 مليون درهم", 3_000_000),
        ("200k", 200_000),
        ("500 MAD", 500),
        ("5 m", 5),
        ("12 mois", 12),
    ],
)
def test_large_numbers(text, number):
    assert to_number(text) == number


@pytest.mark.parametrize(
    "word,cycle,monthly,yearly",
    [
        ("semi-annual", "every 6 months", "1/6", "2"),
        ("bimestriel", "every 2 months", "1/2", "6"),
        ("biweekly", "every 2 weeks", "26/12", "26"),
        ("daily", "daily", "365/12", "365"),
    ],
)
def test_other_cycles_are_offered_when_used(word, cycle, monthly, yearly):
    params = english_choices({"subscriptions": [{"name": "A", "amount": 5, "cycle": word}]})
    sheet = subscription_tracker.build_spec(params)["sheets"][0]
    assert sheet["data_validation"][0]["values"] == [*subscription_tracker.CYCLES, cycle]
    row = sheet["tables"][0]["rows"][0]
    assert row[3] == cycle
    assert f'IF($D4="{cycle}",{monthly},1)' in row[6]
    assert f'IF($D4="{cycle}",{yearly},12)' in row[7]


@pytest.mark.parametrize(
    "item,line",
    [
        ({"quantity": 1, "unit_price": -100}, [1, -100]),
        ({"quantity": -2, "unit_price": 30}, [2, -30]),
        ({"quantity": 3, "total": 300}, [3, 100]),
        ({"amount": "50 €"}, [1, 50]),
        ({"quantity": 2, "unit_price": 10, "total": 20}, [2, 10]),
        ({"unit_price": 10}, [1, 10]),
    ],
)
def test_invoice_lines(item, line):
    spec = invoice.build_invoice_spec({"client": "A", "items": [{"description": "x", **item}]})
    assert spec["sheets"][0]["tables"][0]["rows"][0][1:3] == line


@pytest.mark.parametrize(
    "discount,expected",
    [
        ({"discount": -50}, (False, 50)),
        ({"discount": 50}, (False, 50)),
        ({"discount": "-10%"}, (True, 0.1)),
        ({"discount_percent": 10}, (True, 0.1)),
        ({"discount": 10, "discount_type": "percent"}, (True, 0.1)),
    ],
)
def test_invoice_discounts(discount, expected):
    items = [{"description": "x", "quantity": 1, "unit_price": 200}]
    sheet = invoice.build_invoice_spec({"items": items, **discount})["sheets"][0]
    percent, amount = expected
    blocks = str(sheet["text_blocks"])
    assert (f"{amount}" in blocks) and ("%" in blocks) is percent


def test_arabic_sheets_without_a_table_open_from_the_right(tmp_path):
    def sheet(name, title):
        return {"name": name, "text_blocks": [{"cell": "A1", "text": title}], "tables": []}

    sheets = [sheet("A", "محفظة استثمارية"), sheet("B", "Investment Portfolio")]
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(excel_gen._normalize_spec({"filename": "a.xlsx", "sheets": sheets}), path)
    views = [bool(ws.sheet_view.rightToLeft) for ws in load_workbook(path).worksheets]
    assert views == [True, False]

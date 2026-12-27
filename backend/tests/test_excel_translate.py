"""Template workbooks follow the language of the request without changing a calculation."""

import json
import re
from datetime import date

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen, excel_recalc
from app.services.artifacts.excel_labels import (
    CHOICES,
    KEYWORDS,
    LABELS,
    SHEETS,
    TRANSLATED_PATTERNS,
)
from app.services.artifacts.excel_translate import (
    english_choices,
    request_language,
    translate_categories,
    translate_template,
)
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS
from app.services.patterns.project_plan import coerce_project_plan_params

LOAN = {"loan_amount": 20000, "annual_rate": 0.045, "term_months": 6, "start_date": "2026-01-01"}
UNIT = {"fixed_costs": 1000, "price_per_unit": 9, "variable_cost_per_unit": 4}
TRIP = [
    {"date": "2026-01-02", "category": "~a", "description": "~b", "amount": 50},
    {"date": "2026-01-03", "category": "~c", "amount": 9, "paid_by": "Company", "billable": False},
]
# "~" marks the user's own words, which must stay as they are.
CASES = [
    ("gradebook", {"class_name": "~k", "assessments": [{"name": "~x", "category": "Homework", "max_score": 20}, {"name": "~w", "category": "~z", "max_score": 100}], "students": [{"name": "~a", "scores": [15, 80]}, {"name": "~b", "scores": [8, None]}], "weights": {"Homework": 0.4, "~z": 0.6}, "notes": "~n"}),
    ("gradebook", {"assessments": [{"name": "~x"}], "students": [{"name": "~a", "scores": [15]}]}),
    ("equipment_maintenance", {"equipment": [{"name": "~a", "location": "~l", "last_service": "2030-01-05", "interval_days": 90, "responsible": "~r"}, {"name": "~b"}], "service_log": [{"date": "2030-01-05", "equipment": "~a", "type": "~t", "cost": 20, "notes": "~m"}], "currency": "EUR", "notes": "~n"}),
    ("equipment_maintenance", {"equipment": [{"name": "~a"}]}),
    (
        "equipment_maintenance",
        {"equipment": [{"name": "~a"}], "service_log": [{"equipment": "~a", "cost": 5}]},
    ),
    ("portfolio", {"portfolio_name": "~w", "currency": "EUR", "holdings": [{"symbol": "~a", "name": "~b", "quantity": 10, "average_cost": 20, "current_price": 25}, {"symbol": "~c", "quantity": 5, "average_cost": 20, "current_price": 15}], "notes": "~n"}),
    ("portfolio", {"transactions": [{"date": "2030-01-05", "type": "buy", "symbol": "~a", "quantity": 10, "price": 20}, {"date": "2030-01-09", "type": "sell", "symbol": "~a", "quantity": 3, "price": 22}]}),
    ("survey_results", {"survey_name": "~s", "questions": [{"question": "~q", "type": "rating", "responses": {"Agree": 5, "Neutral": 2}}, {"question": "~r", "type": "choice", "options": ["~o", "~u"], "responses": {"~o": 3, "~u": 4}}, {"question": "~v", "type": "yesno", "responses": {"Yes": 3, "No": 4}}], "notes": "~n"}),
    ("survey_results", {"questions": [{"question": "~q", "type": "yesno", "responses": {"Yes": 3}}]}),
    ("survey_results", {"questions": [{"question": "~0", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~1", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~2", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~3", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~4", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~5", "type": "yesno", "responses": {"Yes": 1}}, {"question": "~6", "type": "yesno", "responses": {"Yes": 1}}]}),
    ("content_calendar", {}),
    ("content_calendar", {"month_start": "2030-01-01", "posts": [{"date": "2030-01-05", "title": "~a", "platform": "~p", "status": "Published", "topic": "~t"}, {"date": "2030-01-06", "title": "~b", "platform": "~q"}], "notes": "~n"}),
    ("workout_log", {}),
    ("workout_log", {"log_name": "~l", "sessions": [{"date": "2030-01-05", "exercise": "~a", "sets": 3, "reps": 8, "weight": 50}, {"date": "2030-01-07", "exercise": "~a", "sets": 3, "reps": 8, "weight": 55}, {"date": "2030-01-07", "exercise": "~b", "sets": 3, "reps": 8, "weight": 20}], "notes": "~n"}),
    ("workout_log", {"sessions": [{"date": "2030-01-05", "exercise": "~a", "sets": 3, "reps": 8, "weight": 50}]}),
    ("amortization", LOAN),
    ("break_even", UNIT),
    ("break_even", {**UNIT, "product_name": "~p", "target_profit": 500}),
    ("budget", {"period": "monthly", "income": [{"source": "~i", "amount": 10}]}),
    ("budget", {"period": "annual", "expenses": [{"category": "~e", "amount": 5}]}),
    ("cashflow_forecast", {"monthly_income": [{"source": "~s", "amount": 5}], "months": 3}),
    (
        "cashflow_forecast",
        {
            "business_name": "~b",
            "months": 3,
            "monthly_expenses": [{"category": "~c", "amount": 3}],
            "extra_items": [
                {"month": 2, "description": "~x", "amount": 5, "direction": "in"},
                {"month": 3, "description": "~y", "amount": 7, "direction": "out"},
            ],
        },
    ),
    ("expense_report", {}),
    ("expense_report", {"employee": "~e", "purpose": "~p", "expenses": TRIP}),
    (
        "invoice",
        {
            "seller": {"name": "~s", "phone": "~1", "email": "~2"},
            "client": {"name": "~c", "id": "~3"},
            "invoice_number": "~4",
            "date": "2026-01-05",
            "due_date": "2026-02-05",
            "items": [{"description": "~x", "quantity": 2, "unit_price": 5}],
            "tax_rate": 0.2,
            "discount": 10,
            "discount_type": "percent",
            "notes": "~n",
        },
    ),
    ("net_worth", {"assets": [{"item": "~i", "value": 5}]}),
    ("net_worth", {"liabilities": [{"category": "~c", "item": "~i", "value": 5}]}),
    (
        "net_worth",
        {
            "assets": [
                {"category": "~a", "item": "~i", "value": 5},
                {"category": "~b", "item": "~j", "value": 6},
            ],
        },
    ),
    (
        "price_list",
        {
            "products": [
                {"name": "~n", "category": "~a", "cost": 5, "price": 9},
                {"name": "~m", "category": "~b", "cost": 4, "price": 8},
            ]
        },
    ),
    ("price_list", {}),
    ("price_list", {"vat_rate": 0.2, "products": [{"name": "~n", "cost": 5, "price": 9}]}),
    ("savings_goal", {"target_amount": 900, "current_saved": 100, "monthly_contribution": 300}),
    ("receivables", {}),
    (
        "receivables",
        {
            "as_of_date": "2026-02-01",
            "notes": "~n",
            "invoices": [
                {
                    "customer": "~a",
                    "invoice_number": "~1",
                    "amount": 100,
                    "paid_amount": 20,
                    "date": "2025-12-01",
                    "due_date": "2026-01-01",
                },
                {"customer": "~b", "amount": 50, "due_date": "2026-03-01"},
                {"customer": "~c", "amount": 70, "paid": 70},
            ],
        },
    ),
    ("project_plan", {}),
    (
        "project_plan",
        {
            "project_name": "~p",
            "deadline": "2026-06-01",
            "notes": "~n",
            "tasks": [
                {
                    "name": "~a",
                    "owner": "~o",
                    "start": "2026-01-05",
                    "end": "2026-01-20",
                    "status": "done",
                    "progress": 1,
                },
                {
                    "name": "~b",
                    "start": "2026-01-21",
                    "end": "2026-02-20",
                    "status": "in progress",
                    "progress": 0.5,
                },
                {"name": "~c", "status": "blocked"},
                {"name": "~d", "milestone": True, "end": "2026-03-01"},
            ],
        },
    ),
    ("project_plan", {"tasks": [{"name": "~a"}]}),
    ("sales_tracker", {}),
    (
        "sales_tracker",
        {
            "period_label": "~q",
            "notes": "~n",
            "sales": [
                {
                    "product": "~a",
                    "quantity": 2,
                    "unit_price": 9,
                    "unit_cost": 4,
                    "date": "2026-01-05",
                    "channel": "~k",
                    "customer": "~u",
                },
                {"product": "~b", "quantity": 3, "unit_price": 5},
            ],
        },
    ),
    ("sales_tracker", {"sales": [{"product": "~a", "quantity": 2, "unit_price": 9}]}),
    ("payroll", {}),
    (
        "payroll",
        {
            "pay_period": "~q",
            "pay_date": "2026-01-31",
            "notes": "~n",
            "employees": [
                {
                    "name": "~a",
                    "role": "~r",
                    "hourly_rate": 20,
                    "hours": 160,
                    "overtime_hours": 5,
                    "tax_rate": 0.2,
                    "deductions": 50,
                },
                {"name": "~b", "salary": 3000, "pay_basis": "salary"},
            ],
        },
    ),
    ("travel_planner", {"activities": ["~a"]}),
    ("travel_planner", {"destination": "~d", "bookings": [{"provider": "~p", "cost": 5}]}),
    (
        "travel_planner",
        {
            "trip_name": "~t",
            "destination": "~d",
            "start_date": "2026-05-01",
            "end_date": "2026-05-04",
            "travelers": 2,
            "notes": "~n",
            "bookings": [
                {"type": "~f", "provider": "~p", "cost": 300, "status": "confirmed", "paid": True},
                {"type": "~h", "cost": 200, "status": "Cancelled", "date": "2026-05-01"},
            ],
            "activities": [{"day": 1, "time": "~9", "activity": "~a", "estimated_cost": 40}],
        },
    ),
    ("timesheet", {}),
    (
        "timesheet",
        {
            "employee": "~e",
            "hourly_rate": 20,
            "week_start": "2026-01-05",
            "entries": [{"project": "~p", "mon": 9, "tue": 13}, {"project": "~q", "wed": 30}],
        },
    ),
    (
        "kpi_report",
        {
            "report_name": "~r",
            "period": "~q",
            "notes": "~n",
            "kpis": [
                {"name": "~a", "unit": "currency", "target": 9, "actual": 8, "category": "~c"},
                {"name": "~b", "unit": "percent", "target": 9, "actual": 8},
                {"name": "~d", "unit": "days", "target": 9, "actual": 8, "higher_is_better": False},
                {"name": "~e", "unit": "heures", "target": 9, "actual": 8},
                {"name": "~f", "unit": "number", "target": 9, "actual": 8},
            ],
        },
    ),
    (
        "kpi_report",
        {
            "kpis": [
                {"name": "~a", "unit": "currency", "target": 9, "actual": 5},
                {"name": "~b", "unit": "currency", "target": 9, "actual": 9},
            ]
        },
    ),
    (
        "kpi_report",
        {
            "kpis": [
                {"name": "~a", "unit": "days", "target": 9, "actual": 5},
                {"name": "~b", "unit": "days", "target": 9, "actual": 9},
            ]
        },
    ),
    (
        "kpi_report",
        {
            "kpis": [
                {"name": "~a", "unit": "hours", "target": 9, "actual": 5},
                {"name": "~b", "unit": "hours", "target": 9, "actual": 9},
            ]
        },
    ),
    (
        "kpi_report",
        {
            "kpis": [
                {"name": "~a", "unit": "number", "target": 9, "actual": 5},
                {"name": "~b", "unit": "number", "target": 9, "actual": 9},
            ]
        },
    ),
    ("event_planner", {"event_name": "~e", "event_date": "2030-06-20"}),
    (
        "event_planner",
        {
            "event_name": "~e",
            "event_date": "2030-06-20",
            "venue": "~v",
            "guest_count": 40,
            "budget_total": 900,
            "guests": [{"name": "~a", "rsvp": "Yes", "plus_ones": 1}, {"name": "~b"}],
            "vendors": [
                {"category": "~c", "name": "~n", "cost": 90, "status": "Confirmed"},
                {"category": "~c", "name": "~m", "cost": 50, "status": "Cancelled"},
            ],
            "tasks": [{"task": "~t", "due_date": "2030-01-15", "owner": "~a", "done": True}],
        },
    ),
    ("inventory", {}),
    (
        "inventory",
        {
            "inventory_name": "~e",
            "categories": ["~c"],
            "locations": ["~l"],
            "items": [
                {
                    "name": "~a",
                    "category": "~c",
                    "location": "~l",
                    "quantity": 1,
                    "min_stock": 2,
                    "purchase_price": 30,
                    "condition": "Good",
                    "status": "Lent Out",
                    "lent_to": "~p",
                },
                {"name": "~b", "status": "Sold"},
            ],
        },
    ),
    ("habit_tracker", {}),
    (
        "habit_tracker",
        {
            "month_start": date.today().replace(day=1).isoformat(),
            "habits": [{"name": "~a", "target": "weekdays"}, {"name": "~b", "active": False}],
            "notes": "~n",
        },
    ),
    ("meal_planner", {"week_start": "2030-01-07"}),
    (
        "meal_planner",
        {
            "week_start": "2030-01-07",
            "meals": [{"day": "Monday", "meal": "Dinner", "dish": "~a"}],
            "shopping_list": [
                {"item": "~b", "quantity": 3, "unit": "pcs", "category": "~c", "have_at_home": 1},
                {"item": "~d", "quantity": 1, "unit": "kg"},
            ],
        },
    ),
    ("shift_schedule", {"week_start": "2030-01-07"}),
    (
        "shift_schedule",
        {
            "team_name": "~e",
            "week_start": "2030-01-07",
            "staff": [{"name": "~a", "role": "~r", "mon": "M", "tue": "N", "sun": "O"}],
        },
    ),
    ("leave_tracker", {"year": 2030}),
    (
        "leave_tracker",
        {
            "year": 2030,
            "employees": [{"name": "~a", "department": "~d", "annual_leave_days": 20}],
            "leave_log": [
                {"employee": "~a", "start": "2030-03-04", "end": "2030-03-06", "status": "Taken"},
                {"employee": "~a", "type": "Sick", "start": "2030-05-06", "status": "Cancelled"},
            ],
        },
    ),
    (
        "expense_split",
        {
            "group_name": "~g",
            "members": ["~a", "~b"],
            "expenses": [{"description": "~x", "paid_by": "~a", "amount": 9}],
        },
    ),
    (
        "expense_split",
        {
            "group_name": "~g",
            "members": ["~a", "~b"],
            "expenses": [
                {"description": "~x", "paid_by": "~a", "amount": 9, "shares": {"~a": 2, "~b": 1}},
                {"description": "~y", "paid_by": "~b", "amount": 3},
            ],
        },
    ),
    ("crm_pipeline", {}),
    ("crm_pipeline", {"notes": "~n", "deals": [{"name": "~a", "value": 5, "owner": "~o"}]}),
    (
        "crm_pipeline",
        {
            "pipeline_name": "~p",
            "deals": [
                {"name": "~a", "value": 90, "stage": "Lead", "probability": 0.2},
                {"name": "~b", "value": 50, "stage": "Won", "company": "~c"},
                {"name": "~d", "value": 40, "stage": "~s", "expected_close": "2030-01-05"},
            ],
        },
    ),
    ("subscription_tracker", {}),
    (
        "subscription_tracker",
        {
            "subscriptions": [
                {"name": "~a", "category": "~c", "amount": 90, "cycle": "yearly"},
                {"name": "~b", "amount": 5, "active": False},
                {"name": "~d", "amount": 5, "cycle": "weekly", "next_renewal": "2030-01-05"},
            ]
        },
    ),
]
SETTINGS = {"type", "operator", "number_format", "error_style", "cell", "start_cell"}
SETTINGS |= {"fill", "edge", "align", "font_color"}
# Same spelling in French, formats and alignments.
SAME = {
    "Client",
    "Plan",
    "Budget",
    "Date",
    "Description",
    "Destination",
    "Source",
    "Total",
    "Type",
    "Excellent",
    "Garage",
    "Notes",
    "Code",
    "Codes",
    "center",
    "right",
    "mmm yyyy",
    "yyyy-mm-dd",
    "kg",
    "ml",
}


def spec_of(pattern, params):
    return excel_gen._normalize_spec(PATTERN_BUILDERS[pattern](params))


def texts(value, key=""):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from texts(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item, key)
    elif isinstance(value, str) and key not in SETTINGS:
        yield key, value


def is_formula(text):
    return bool(re.match(r"=|AND\(|\$[A-Z]+\d+=", text))


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("pattern,params", CASES)
def test_no_english_is_left_and_own_words_are_kept(pattern, params, language):
    english = spec_of(pattern, params)
    translated = translate_template(english, pattern, language, params)
    before = {text for _, text in texts(english)}
    for key, text in texts(translated):
        if key == "filename" or "~" in text or is_formula(text) or text in SAME:
            continue
        assert text not in before or not re.search("[A-Za-z]{2}", text), text
        assert not re.search(r"\b(?:the|and|this|each|with|per|sums)\b", text), text
    joined = json.dumps(translated, ensure_ascii=False, default=str)
    for word in set(re.findall("~.", json.dumps(english, ensure_ascii=False, default=str))):
        assert word in joined


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("pattern,params", CASES)
def test_formulas_keep_their_cells_and_refer_to_renamed_sheets(pattern, params, language):
    english = spec_of(pattern, params)
    translated = translate_template(english, pattern, language, params)
    names = {sheet["name"] for sheet in translated["sheets"]}
    old = {sheet["name"] for sheet in english["sheets"]}
    pairs = list(zip(texts(english), texts(translated), strict=True))
    shape = lambda text: re.sub(r"'[^']+'!|\w+!", "S!", re.sub(r'"[^"]*"', '""', text))  # noqa: E731
    for (_, before), (_, after) in pairs:
        # A range has no spaces, unlike a note that mentions a cell.
        if not is_formula(before) and not re.fullmatch(r"\S+![$A-Z]\S*", before):
            continue
        assert shape(before) == shape(after)
        assert set(re.findall(r"'([^']+)'!", after)) <= names
        assert not re.search(rf"(?<![\w'])(?:{'|'.join(old)})!", after)


def test_choices_change_in_cells_lists_and_formulas_together():
    spec = translate_template(
        spec_of("expense_report", {"expenses": TRIP}), "expense_report", "fr", {"expenses": TRIP}
    )
    text = json.dumps(spec, ensure_ascii=False, default=str)
    assert '["Personnel", "Entreprise"]' in text
    assert '\\"Personnel\\"' in text and '\\"Personal\\"' not in text
    rows = spec["sheets"][0]["tables"][0]["rows"]
    assert "Entreprise" in rows[1] and "Company" not in rows[1]


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
@pytest.mark.parametrize(
    "pattern",
    [
        "habit_tracker",
        "meal_planner",
        "content_calendar",
        "workout_log",
        "gradebook",
        "equipment_maintenance",
        "portfolio",
        "survey_results",
    ],
)
@pytest.mark.parametrize("language", ["fr", "ar"])
async def test_translated_plans_give_the_same_numbers(
    tmp_path, monkeypatch, excel_calculation, pattern, language
):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    today = date.today()
    params = {
        "habit_tracker": {"habits": [{"name": "~a"}, {"name": "~b"}]},
        "meal_planner": {
            "meals": [{"day": "Friday", "meal": "Lunch", "dish": "~a"}],
            "shopping_list": [{"item": "~b", "quantity": 3, "unit": "pcs", "have_at_home": 1}],
        },
        "content_calendar": {
            "posts": [
                {"date": today.isoformat(), "title": "~a", "platform": "~p", "status": "Published"},
                {"date": today.isoformat(), "title": "~b", "platform": "~p", "status": "Drafting"},
            ]
        },
        "workout_log": {
            "sessions": [
                {"date": "2030-01-05", "exercise": "~a", "sets": 3, "reps": 8, "weight": 50},
                {"date": "2030-01-07", "exercise": "~a", "sets": 2, "reps": 5, "weight": 60},
            ]
        },
        "gradebook": {
            "assessments": [
                {"name": "~x", "category": "Homework", "max_score": 20},
                {"name": "~y", "category": "Exam", "max_score": 20},
            ],
            "students": [{"name": "~a", "scores": [15, 12]}, {"name": "~b", "scores": [8, None]}],
            "weights": {"Homework": 0.4, "Exam": 0.6},
        },
        "equipment_maintenance": {
            "equipment": [{"name": "~a", "last_service": today.isoformat(), "interval_days": 20}],
            "service_log": [{"equipment": "~a", "type": "Repair", "cost": 25}],
        },
        "portfolio": {
            "transactions": [
                {"date": "2030-01-05", "type": "buy", "symbol": "~a", "quantity": 9, "price": 20},
                {"date": "2030-01-09", "type": "sell", "symbol": "~a", "quantity": 3, "price": 22},
            ]
        },
        "survey_results": {
            "questions": [
                {"question": "~q", "type": "rating", "responses": {"Agree": 5, "No opinion": 2}},
                {"question": "~r", "type": "yesno", "responses": {"Yes": 3, "No": 4}},
            ]
        },
    }[pattern]
    english = spec_of(pattern, params)
    if pattern == "habit_tracker":
        for row in english["sheets"][0]["tables"][0]["rows"][: today.day]:
            row[2] = "✓"
    numbers = []
    for spec in (english, translate_template(english, pattern, language, params)):
        path = tmp_path / f"{len(numbers)}.xlsx"
        excel_gen._build_xlsx(spec, path)
        results = await excel_recalc.calculate(path)
        assert not [cell for cell, value in results.items() if excel_recalc.is_error(value)]
        sheets = load_workbook(path).sheetnames
        numbers.append(
            {
                (sheets.index(sheet), cell): value
                for (sheet, cell), value in results.items()
                if isinstance(value, (int, float))
            }
        )
    assert numbers[0] == numbers[1] and any(numbers[0].values())


def test_a_label_used_by_the_user_is_not_translated():
    params = {"income": [{"source": "Deposit", "amount": 10}]}
    spec = translate_template(spec_of("budget", params), "budget", "fr", params)
    assert spec["sheets"][0]["tables"][0]["rows"][0][0] == "Deposit"


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
@pytest.mark.parametrize("stages", [None, ["Piste", "Devis envoyé", "Gagné", "Perdu"]])
@pytest.mark.parametrize("won,lost", [("Won", "Lost"), ("gagnée", "Perdu")])
async def test_each_french_deal_is_counted_once(
    tmp_path, monkeypatch, excel_calculation, stages, won, lost
):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    names = ("piste", "Proposition", won, lost)
    deals = [{"name": str(i), "value": 10**i, "stage": name} for i, name in enumerate(names)]
    params = english_choices({"deals": deals, "stages": stages})
    path = tmp_path / "book.xlsx"
    spec = translate_template(spec_of("crm_pipeline", params), "crm_pipeline", "fr", params)
    excel_gen._build_xlsx(spec, path)
    results = await excel_recalc.calculate(path)
    sheet = load_workbook(path)["Étapes"]
    rows = {row[0].value: row[0].row for row in sheet.iter_rows(min_row=9, max_col=1)}
    counts = {name: results["Étapes", f"B{rows[name]}"] for name in ("Piste", "Gagné", "Perdu")}
    assert counts == {"Piste": 1, "Gagné": 1, "Perdu": 1}
    assert results["Étapes", f"B{rows['Total']}"] == 4
    assert results["Étapes", "B3"] == 11 and results["Étapes", "B4"] == 111


@pytest.mark.parametrize(
    "word,expected",
    [("publié", "Publié"), ("Programmée", "Programmé"), ("منشور", "Publié"), ("idée", "Idée")],
)
def test_post_statuses_match_the_dropdown(word, expected):
    params = english_choices({"posts": [{"title": "~a", "platform": "~p", "status": word}]})
    spec = translate_template(spec_of("content_calendar", params), "content_calendar", "fr", params)
    assert spec["sheets"][0]["tables"][0]["rows"][0][4] == expected
    formulas = " ".join(text for _, text in texts(spec) if is_formula(text))
    assert '"Publié"' in formulas and '"Published"' not in formulas


def test_a_word_is_only_a_stage_in_the_pipeline():
    params = {"employees": [{"name": "A", "role": "Lead", "salary": 10}]}
    spec = translate_template(spec_of("payroll", params), "payroll", "fr", params)
    assert "Lead" in spec["sheets"][0]["tables"][0]["rows"][0]


def test_other_templates_and_english_requests_stay_as_they_are():
    params = {"target_amount": 900, "monthly_contribution": 300}
    spec = spec_of("savings_goal", params)
    assert translate_template(spec, "savings_goal", "en", params) is spec
    assert translate_template(spec, "unknown", "fr", params) is spec


@pytest.mark.parametrize(
    "text,language",
    [
        ("Fais une facture pour le client Atlas avec 20 % de TVA", "fr"),
        ("Crée un budget mensuel", "fr"),
        ("tableau d'amortissement d'un prêt de 20000 €", "fr"),
        ("أنشئ ملف Excel لميزانية شهرية", "ar"),
        ("Make a monthly budget with rent and food", "en"),
        ("Create an invoice for the client Café de la Paix", "en"),
        ("Excel budget 2026", "en"),
        ("", "en"),
    ],
)
def test_request_language(text, language):
    assert request_language(text) == language


@pytest.mark.parametrize(
    "request_text,pattern",
    [
        ("Fais une facture pour Atlas : 3 chaises à 40 €", "invoice"),
        ("Tableau d'amortissement d'un prêt de 20000 €", "amortization"),
        ("Une note de frais pour mon voyage", "expense_report"),
        ("Calcule mon seuil de rentabilité", "break_even"),
        ("Prévisions de trésorerie sur 12 mois", "cashflow_forecast"),
        ("Quel est mon patrimoine ?", "net_worth"),
        ("Une liste de prix pour ma boutique", "price_list"),
        ("Je veux économiser 9000 € pour une voiture", "savings_goal"),
        ("أنشئ فاتورة للعميل أطلس", "invoice"),
        ("جدول سداد القرض", "amortization"),
        ("ميزانية شهرية", "budget"),
        ("Fais une feuille d'heures pour cette semaine", "timesheet"),
        ("Un tableau pour suivre mes abonnements", "subscription_tracker"),
        ("جدول لتسجيل ساعات العمل", "timesheet"),
        ("جدول لمتابعة الاشتراكات", "subscription_tracker"),
        ("Fais un plan de projet avec 5 tâches", "project_plan"),
        ("Suivi des ventes de ma boutique", "sales_tracker"),
        ("Un suivi de mes habitudes quotidiennes", "habit_tracker"),
        ("Un tableau pour les notes de mes élèves", "gradebook"),
        ("جدول لنقاط ودرجات الطلاب", "gradebook"),
        ("Un plan d'entretien des machines de l'atelier", "equipment_maintenance"),
        ("جدول صيانة آلات الورشة", "equipment_maintenance"),
        ("Suis mon portefeuille d'actions à la bourse", "portfolio"),
        ("جدول لمتابعة محفظتي من الأسهم", "portfolio"),
        ("Résume les résultats de notre sondage", "survey_results"),
        ("لخص نتائج الاستبيان في جدول", "survey_results"),
        ("Un calendrier éditorial pour mes réseaux sociaux", "content_calendar"),
        ("جدول لخطة المحتوى على إنستغرام", "content_calendar"),
        ("Un carnet pour suivre ma musculation", "workout_log"),
        ("جدول لتسجيل تماريني في النادي", "workout_log"),
        ("جدول لمتابعة عاداتي اليومية", "habit_tracker"),
        ("Planifie mes repas de la semaine", "meal_planner"),
        ("جدول وجبات الأسبوع مع قائمة التسوق", "meal_planner"),
        ("Inventaire de mes appareils", "inventory"),
        ("جرد أغراض المنزل", "inventory"),
        ("Un tableau pour organiser mon mariage", "event_planner"),
        ("جدول تنظيم حفل زفاف", "event_planner"),
        ("Planning des équipes de la semaine", "shift_schedule"),
        ("جدول المناوبات للأسبوع", "shift_schedule"),
        ("Suivi des congés de mon équipe", "leave_tracker"),
        ("جدول إجازات الموظفين", "leave_tracker"),
        ("Partager les dépenses de la colocation", "expense_split"),
        ("تقسيم المصاريف بين الأصدقاء", "expense_split"),
        ("Un tableau des indicateurs clés du trimestre", "kpi_report"),
        ("جدول مؤشرات الأداء", "kpi_report"),
        ("Un pipeline commercial avec mes affaires", "crm_pipeline"),
        ("جدول لمتابعة مسار المبيعات", "crm_pipeline"),
        ("Un tableau de mes factures impayées", "receivables"),
        ("Prépare la fiche de paie de deux employés", "payroll"),
        ("جدول مهام المشروع", "project_plan"),
        ("سجل المبيعات الشهرية", "sales_tracker"),
        ("جدول رواتب الموظفين", "payroll"),
        ("جدول مستحقات العملاء", "receivables"),
        ("Organise mon voyage à Rome dans un tableau", "travel_planner"),
        ("Un tableau pour nos vacances en Espagne", "travel_planner"),
        ("جدول لرحلة إلى إسطنبول", "travel_planner"),
    ],
)
def test_french_and_arabic_requests_reach_the_templates(request_text, pattern):
    assert pattern in excel_gen._shortlist_patterns(request_text)


@pytest.mark.parametrize(
    "word", ["ميزانية", "لميزانية", "الميزانية", "للميزانية", "بالميزانية", "وميزانية", "ولميزانية"]
)
def test_arabic_words_are_found_with_their_prefixes(word):
    brief = f"أنشئ ملف إكسل {word} شهرية"
    assert excel_gen._PATTERN_GATE_RE.search(brief)
    assert excel_gen._shortlist_patterns(brief)[0] == "budget"


def test_arabic_prefixes_do_not_match_other_words():
    assert "invoice" not in excel_gen._shortlist_patterns("قائمة الفواكه والخضروات")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "brief,language,name",
    [
        ("Crée une facture pour le client Atlas : 3 jours à 450 €", None, "French"),
        ("Create an invoice for Atlas: 3 days at 450", "ar", "Arabic"),
        ("Create an invoice for Atlas: 3 days at 450", None, None),
    ],
)
async def test_the_model_is_asked_for_texts_in_the_language_of_the_request(
    monkeypatch, brief, language, name
):
    asked = []

    async def reply(messages, **kwargs):
        asked.append(messages[-1]["content"])
        return '{"pattern": "none", "params": {}}'

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    assert await excel_gen._try_pattern_spec(brief, "", language=language) is None
    assert ("titles in" in asked[0]) == bool(name)
    assert not name or f"titles in {name}" in asked[0]


@pytest.mark.parametrize(
    "language,expected",
    [("fr", ["Hébergement", "repas", "Taxi", "Food"]), ("ar", ["إقامة", "وجبات", "Taxi", "Food"])],
)
def test_common_english_categories_are_translated_unless_the_user_wrote_them(language, expected):
    names = ["Accommodation", "meals", "Taxi", "Food"]
    params = {"expenses": [{"category": name, "amount": 5} for name in names]}
    result = translate_categories(params, language, "Une note de frais, catégorie Food")
    assert [row["category"] for row in result["expenses"]] == expected
    assert params["expenses"][0]["category"] == "Accommodation"
    assert translate_categories(params, "en", "") is params


@pytest.mark.parametrize(
    "cycle,status,expected",
    [
        ("annuel", "résilié", ("yearly", False)),
        ("Annuelle", "Actif", ("yearly", True)),
        ("hebdomadaire", "non", ("weekly", False)),
        ("par mois", None, ("monthly", True)),
        ("سنوي", "ملغى", ("yearly", False)),
        ("أسبوعي", "نشط", ("weekly", True)),
        ("yearly", "cancelled", ("yearly", False)),
    ],
)
@pytest.mark.asyncio
async def test_choices_written_in_french_or_arabic_are_understood(
    monkeypatch, cycle, status, expected
):
    entry = {"name": "annuel", "amount": 300, "cycle": cycle, "active": status}

    async def reply(messages, **kwargs):
        params = {"subscriptions": [entry]}
        return json.dumps({"pattern": "subscription_tracker", "params": params})

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    spec, _ = await excel_gen._try_pattern_spec("Track my subscriptions", "")
    row = spec["sheets"][0]["tables"][0]["rows"][0]
    # The name is the user's own word.
    assert (row[0], row[3], row[8]) == (
        "annuel",
        expected[0],
        "Active" if expected[1] else "Cancelled",
    )


@pytest.mark.parametrize(
    "status,progress,expected",
    [
        ("terminée", 1, ("Completed", 1)),
        ("En cours", 0.5, ("In Progress", 0.5)),
        ("en cours", 40, ("In Progress", 0.4)),
        ("à faire", 1, ("Not Started", 0.01)),
        ("مكتمل", 100, ("Completed", 1)),
    ],
)
def test_task_statuses_and_progress(status, progress, expected):
    task = {"name": "~a", "status": status, "progress": progress}
    params = english_choices({"tasks": [task]})
    (normalized,) = coerce_project_plan_params(params)["tasks"]
    assert (normalized["status"], normalized["progress"]) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language,statuses,paid,expected",
    [
        (
            "fr",
            ["confirmé", "en attente", "annulée"],
            "oui",
            ["Confirmé", "En attente", "Annulé", "Oui", "Vol", "voyage_Rome.xlsx"],
        ),
        (
            "ar",
            ["مؤكد", "قيد الانتظار", "ملغى"],
            "نعم",
            ["مؤكد", "قيد الانتظار", "ملغى", "نعم", "طيران", "Rome_trip.xlsx"],
        ),
        (
            "en",
            ["confirmed", "pending", "canceled"],
            "yes",
            ["Confirmed", "Pending", "Cancelled", "Yes", "Flight", "Rome_trip.xlsx"],
        ),
    ],
)
async def test_booking_statuses_match_the_dropdown(monkeypatch, language, statuses, paid, expected):
    bookings = [{"type": "Flight", "cost": 90, "status": s, "paid": paid} for s in statuses]

    async def reply(messages, **kwargs):
        params = {"destination": "Rome", "bookings": bookings}
        return json.dumps({"pattern": "travel_planner", "params": params})

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    spec, _ = await excel_gen._try_pattern_spec("Plan my trip to Rome", "", language=language)
    sheet = spec["sheets"][2]
    rows = sheet["tables"][0]["rows"][:3]
    assert [row[4] for row in rows] == expected[:3]
    assert sheet["data_validation"][0]["values"] == expected[:3]
    assert [rule["value"] for rule in sheet["conditional_formats"][0]["rules"]] == expected[:3]
    assert (rows[0][5], rows[0][0].capitalize()) == (expected[3], expected[4])
    assert spec["filename"] == expected[5]
    # The amount already paid is found with the translated word.
    formulas = [text for _, text in texts(spec["sheets"][0]) if "SUMIF" in text]
    assert f'"{expected[2]}"' in formulas[0] and f'"<>{expected[3]}"' in formulas[0]
    assert f'"{expected[3]}"' in formulas[1]


def test_every_translated_choice_is_understood():
    """What the app writes in a dropdown is also what it can read back."""
    keys = {"weekly": "cycle", "monthly": "cycle", "quarterly": "cycle", "yearly": "cycle"}
    keys |= {"Active": "status", "Cancelled": "status", "in": "direction", "out": "direction"}
    keys |= {"Completed": "status", "Blocked": "status", "On Hold": "status"}
    keys |= {"Not Started": "status", "Hourly": "basis", "Monthly": "basis"}
    keys |= {"Confirmed": "status"}
    keys |= {"Personal": "paid_by", "Company": "paid_by", "Yes": "billable", "No": "billable"}
    for choice, key in keys.items():
        for word in CHOICES[choice]:
            assert english_choices({key: word})[key].lower() == choice.lower(), word


def test_tables_are_complete():
    assert set(KEYWORDS) == TRANSLATED_PATTERNS == set(PATTERN_BUILDERS)
    for table in (CHOICES, LABELS, SHEETS):
        for pair in table.values():
            assert len(pair) == 2 and all(pair)
            assert re.search("[\u0620-\u064a]", pair[1])
    for index in (0, 1):
        names = [pair[index] for pair in SHEETS.values()]
        assert len(set(names)) == len(names)
        assert all(len(name) <= 31 and not re.search(r"['\[\]:*?/\\]", name) for name in names)


@pytest.mark.asyncio
async def test_a_french_request_gets_a_french_workbook(monkeypatch):
    async def reply(messages, **kwargs):
        params = {"client": "Atlas", "items": [["Chaise", 3, 40]], "tax_rate": 0.2}
        return json.dumps({"pattern": "invoice", "params": params})

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    # The agent often rewrites the request in English.
    spec, pattern = await excel_gen._try_pattern_spec(
        "Invoice for Atlas with 3 chairs", "", language="fr"
    )
    assert pattern == "invoice" and spec["sheets"][0]["name"] == "Facture"
    assert "TVA (20 %)" in [text for _, text in texts(spec)]


def test_only_arabic_sheets_open_from_the_right(tmp_path):
    params = {"income": [{"source": "راتب", "amount": 10}]}
    for language, expected in (("ar", True), ("fr", False), ("en", False)):
        path = tmp_path / f"{language}.xlsx"
        excel_gen._build_xlsx(
            translate_template(spec_of("budget", params), "budget", language, params), path
        )
        assert bool(load_workbook(path).worksheets[0].sheet_view.rightToLeft) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pattern,params,known",
    [
        ("expense_report", {"expenses": TRIP}, 50),
        *(
            (*next(case for case in reversed(CASES) if case[0] == name), known)
            for name, known in (
                ("timesheet", 24),
                ("subscription_tracker", 90),
                ("receivables", 80),
                ("project_plan", 1),
                ("sales_tracker", 18),
                ("payroll", 3000),
                # 300 booked and 40 of activities: the cancelled 200 do not count.
                ("travel_planner", 340),
            )
        ),
    ],
)
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_translated_workbooks_calculate_the_same_numbers(
    tmp_path, monkeypatch, excel_calculation, pattern, params, known
):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    results = {}
    for language in ("en", "fr", "ar"):
        path = tmp_path / f"{language}.xlsx"
        spec = spec_of(pattern, params)
        excel_gen._build_xlsx(translate_template(spec, pattern, language, params), path)
        values = (await excel_recalc.calculate(path)).values()
        results[language] = [value for value in values if not isinstance(value, str)]
    assert known in results["en"]
    assert results["en"] == results["fr"] == results["ar"]


def test_labels_next_to_filled_cells_are_not_cut_off(tmp_path):
    path = tmp_path / "book.xlsx"
    params = {"target_amount": 900, "current_saved": 100, "monthly_contribution": 300}
    excel_gen._build_xlsx(spec_of("savings_goal", params), path)
    sheet = load_workbook(path).worksheets[0]
    labels = [
        str(row[0].value) for row in sheet.iter_rows(max_col=2) if row[0].value and row[1].value
    ]
    longest = max((label for label in labels if not label.startswith("=")), key=len)
    assert sheet.column_dimensions["A"].width >= len(longest)


def test_long_titles_do_not_widen_their_column(tmp_path):
    path = tmp_path / "book.xlsx"
    spec = {
        "sheets": [
            {
                "name": "A",
                "column_widths": {"A": 10},
                "text_blocks": [
                    {"cell": "A1", "text": "A long title with nothing beside it"},
                    {"cell": "A2", "text": "x" * 200},
                    {"cell": "A3", "text": "Short"},
                    {"cell": "B3", "text": 1},
                ],
            }
        ]
    }
    excel_gen._build_xlsx(excel_gen._normalize_spec(spec), path)
    assert load_workbook(path).worksheets[0].column_dimensions["A"].width == 10


def test_arabic_notes_have_an_arabic_heading(tmp_path):
    params = {"income": [{"source": "راتب", "amount": 10}]}
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(
        translate_template(spec_of("budget", params), "budget", "ar", params), path
    )
    values = [str(cell.value) for row in load_workbook(path).worksheets[0] for cell in row]
    assert any(value.startswith("ملاحظات: ") for value in values)
    assert not any("Notes" in value for value in values)


def test_items_use_the_translated_default_categories_and_places():
    items = [{"name": "~a", "category": "Electronics", "location": "Home Office"}]
    params = translate_categories({"items": items, "categories": ["Tools"]}, "fr", "Inventaire")
    assert params["categories"] == ["Outils"]
    assert params["items"][0] == {
        "name": "~a",
        "category": "Électronique",
        "location": "Bureau",
    }

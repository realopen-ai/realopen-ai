"""File names of the templates say what the file is once."""

import pytest

from app.services.patterns import PATTERN_BUILDERS

SURVEY = {"questions": [{"question": "Q", "type": "yesno", "responses": {"Yes": 1}}]}
CLASS = {"assessments": [{"name": "T"}], "students": [{"name": "S", "scores": [1]}]}
SPLIT = {"members": ["A", "B"], "expenses": [{"description": "x", "paid_by": "A", "amount": 1}]}
TRIP = {"activities": [{"activity": "Walk"}]}
STAFF = {"employees": [{"name": "A", "rate": 100, "pay_basis": "monthly"}]}
ITEMS = {"items": [{"description": "x", "unit_price": 1}]}
COSTS = {"expenses": [{"category": "Rent", "amount": 1}]}


@pytest.mark.parametrize(
    "pattern, params, name",
    [
        ("survey_results", SURVEY, "survey_results"),
        ("survey_results", {**SURVEY, "survey_name": "Customer Survey"}, "customer_survey_results"),
        ("survey_results", {**SURVEY, "survey_name": "Sondage clients"}, "sondage_clients"),
        ("survey_results", {**SURVEY, "survey_name": "نتائج الاستبيان"}, "نتائج_الاستبيان"),
        ("survey_results", {**SURVEY, "survey_name": "Feedback"}, "feedback_survey_results"),
        ("gradebook", {**CLASS, "class_name": "Math Gradebook"}, "math_gradebook"),
        ("gradebook", {**CLASS, "class_name": "Notes 5e B"}, "notes_5e_b"),
        ("expense_split", {**SPLIT, "group_name": "Trip expense split"}, "trip_expense_split"),
        (
            "event_planner",
            {"event_name": "Wedding plan", "event_date": "2027-05-05"},
            "Wedding_plan",
        ),
        ("travel_planner", {**TRIP, "trip_name": "Rome Trip"}, "Rome_Trip"),
        ("travel_planner", {**TRIP, "trip_name": "Voyage à Rome"}, "Voyage_à_Rome"),
        ("travel_planner", {**TRIP, "trip_name": "رحلة إلى روما"}, "رحلة_إلى_روما"),
        ("travel_planner", {**TRIP, "destination": "Lisbon"}, "Lisbon_trip"),
        ("project_plan", {"project_name": "New App project"}, "New_App_project_plan"),
        ("project_plan", {"project_name": "Plan de projet"}, "Plan_de_projet"),
        ("price_list", {"list_name": "Price list 2027"}, "price_list_2027"),
        ("price_list", {"list_name": "Liste de prix"}, "liste_de_prix"),
        ("payroll", {**STAFF, "pay_period": "Paie de mars 2026"}, "paie_de_mars_2026"),
        ("payroll", {**STAFF, "pay_period": "mars 2026"}, "payroll_mars_2026"),
        ("invoice", {**ITEMS, "invoice_number": "Facture 12"}, "Facture_12"),
        ("invoice", {**ITEMS, "invoice_number": "2026/001"}, "invoice_2026_001"),
        ("budget", {**COSTS, "period": "Budget 2027"}, "budget_2027"),
        ("budget", {**COSTS, "period": "2026/2027"}, "2026_2027_budget"),
    ],
)
def test_the_kind_of_document_is_not_repeated(pattern, params, name):
    assert PATTERN_BUILDERS[pattern](params)["filename"] == f"{name}.xlsx"

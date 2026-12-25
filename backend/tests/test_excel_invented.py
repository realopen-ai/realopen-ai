"""Values that a model adds to a template by itself are taken out."""

import pytest

from app.services.artifacts.excel_invented import drop_invented

WEDDING = {
    "event_name": "Wedding",
    "budget_total": 8500,
    "currency": "EGP",
    "guest_count": 80,
    "venue": None,
    "vendors": None,
}


def _names(params: dict) -> list:
    return [params["venue"], *(vendor["name"] for vendor in params["vendors"])]


def test_a_vendor_is_not_named_after_its_price():
    vendors = [{"category": "Venue", "name": "2,500"}, {"category": "Food", "name": "Chez 25"}]
    params = {"venue": "2500", "vendors": vendors}
    kept = drop_invented("event_planner", params, "venue 2500")
    assert _names(kept) == [None, "Venue", "Chez 25"]


@pytest.mark.parametrize(
    ("words", "scores"),
    [
        ("Lina 14, 16 and 12; Omar 9, 11 and 13.", [[14, 16, 12], [9, 11, 13]]),
        ("Lina: 14, 16, 12\nOmar: 9.5, 11, 13", [[14, 16, 12], [9.5, 11, 13]]),
        ("Lina ١٤، ١٦ و ١٢ و Omar ٩، ١١ و ١٣", [[14, 16, 12], [9, 11, 13]]),
        ("Lina 14, 16 and 12; Omar was ill", [[None] * 3] * 2),
        ("Lina 14/20, 16/20, 12/20; Omar 9/20, 11/20, 13/20", [[None] * 3] * 2),
        ("Lina and Omar", [[None] * 3] * 2),
    ],
)
def test_scores_that_the_model_lost_are_read_from_the_request(words, scores):
    params = {
        "assessments": [{"name": f"Test {number}"} for number in (1, 2, 3)],
        "students": [{"name": name, "scores": [None] * 3} for name in ("Lina", "Omar")],
    }
    found = drop_invented("gradebook", params, words)
    assert [student["scores"] for student in found["students"]] == scores


def test_a_made_up_budget_and_currency_are_dropped():
    words = "Plan a wedding for 50 adults and 30 children: venue 2500, catering 4000."
    kept = drop_invented("event_planner", WEDDING, words)
    assert kept == {**WEDDING, "budget_total": None, "currency": None}
    assert WEDDING["budget_total"] == 8500


@pytest.mark.parametrize(
    "words",
    [
        "A wedding for 80 guests with a budget of 8,500 dollars",
        "Un mariage, 80 invités, budget 8 500 €",
        "Mariage de 80 personnes, budget de 8,5 k MAD",
        "حفل زفاف لـ 80 ضيفًا بميزانية ٨٥٠٠ جنيه",
        "80 guests, 106.25 USD each",
        "Eighty guests, eight thousand five hundred pounds",
    ],
)
def test_what_the_request_gives_stays(words):
    assert drop_invented("event_planner", WEDDING, words) == WEDDING


@pytest.mark.parametrize(
    ("words", "stays"),
    [
        ("Facture avec TVA 20 %, 3 jours à 450", False),
        ("Invoice as PDF: 3 days at 450", False),
        ("Invoice in SEK: 3 days at 450", True),
        ("3 jours à 450dh", True),
        ("فاتورة بمبلغ 450 ريال", True),
        ("Adhérents du club : 450", False),
    ],
)
def test_a_currency_needs_one_in_the_request(words, stays):
    params = drop_invented("invoice", {"currency": "SEK"}, words)
    assert params["currency"] == ("SEK" if stays else None)


@pytest.mark.parametrize(
    ("scores", "words", "scale"),
    [
        ([14, 16], "Notes : Lina 14 et 16", 20),
        ([7, 9.5], "Notes : Lina 7 et 9,5", 10),
        ([14, 16], "Lina 14 and 16 out of 100", 100),
        ([14, 65], "Lina 14 and 65", 100),
        ([14, None], "Lina 14", 100),
    ],
)
def test_low_grades_are_not_out_of_100(scores, words, scale):
    params = {
        "assessments": [{"name": "Test 1", "max_score": 100}, {"name": "Test 2"}],
        "students": [{"name": "Lina", "scores": scores}],
    }
    found = drop_invented("gradebook", params, words)["assessments"]
    assert [item.get("max_score", 100) for item in found] == [scale, scale]

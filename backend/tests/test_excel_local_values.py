"""Numbers, dates and currencies that a model writes the French or Arabic way."""

import pytest

from app.services.patterns.meal_planner import (
    MEALS,
    build_meal_planner_spec,
    coerce_meal_planner_params,
)
from app.services.patterns.subscription_tracker import coerce_subscription_tracker_params
from app.services.patterns.utils import (
    currency_fmt,
    read_day_first,
    to_amount,
    to_iso_date,
    to_number,
    to_rate,
)


@pytest.mark.parametrize(
    "text,number",
    [
        ("1 200,50 €", 1200.5),
        ("1\u202f200,50 €", 1200.5),
        ("1.200,50 €", 1200.5),
        ("1,200.50", 1200.5),
        ("13,49 €", 13.49),
        ("0,5", 0.5),
        ("0,500", 0.5),
        ("-5,5", -5.5),
        ("1,200", 1200),
        ("$1,234,567", 1234567),
        ("1.234.567", 1234567),
        ("12.500", 12.5),
        ("1.250 €", 1250),
        ("1.459 €/L", 1.459),
        ("1.459 € par litre", 1.459),
        ("1.250 € / lot", 1250),
        ("MAD 12.500", 12500),
        ("$12.500", 12.5),
        ("12.500 DT", 12.5),  # Tunisian dinars have three decimals
        ("1.250 k€", 1250),
        ("0.500 €", 0.5),
        ("1'200.50 CHF", 1200.5),
        ("-$50", -50),
        (".5", 0.5),
        ("12 k€", 12000),
        ("$1.2k", 1200),
        ("5 km", 5),
        ("٣٠٠٠ درهم", 3000),
        ("١٬٢٠٠٫٥", 1200.5),
        ("20 %", 20),
        # Several numbers have no single value.
        ("2 x 45", None),
        ("3-5", None),
        ("abc", None),
        ("", None),
    ],
)
def test_numbers(text, number):
    assert to_number(text) == number


@pytest.mark.parametrize(
    "text,rate", [("5,5 %", 0.055), ("٢٠٪", 0.2), ("0,2", 0.2), ("20", 0.2), (0.065, 0.065)]
)
def test_rates(text, rate):
    assert to_rate(text) == pytest.approx(rate)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("2026-3-4", "2026-03-04"),
        ("2026/03/04", "2026-03-04"),
        ("2026-03-04T10:00:00Z", "2026-03-04"),
        ("4 mars 2026", "2026-03-04"),
        ("1er décembre 2026", "2026-12-01"),
        ("15 août 2026", "2026-08-15"),
        ("3 juil. 2026", "2026-07-03"),
        ("4th March 2026", "2026-03-04"),
        ("Sept 9, 2026", "2026-09-09"),
        ("٤ مارس ٢٠٢٦", "2026-03-04"),
        ("5 أبريل 2026", "2026-04-05"),
        ("10 غشت 2026", "2026-08-10"),
        ("31/12/2026", "2026-12-31"),
        ("12/31/2026", "2026-12-31"),
        ("05/05/2026", "2026-05-05"),
        # Two readings, an impossible day, no day, no month.
        ("03/04/2026", None),
        ("31 février 2026", None),
        ("mars 2026", None),
        ("4 lundi 2026", None),
    ],
)
def test_dates(text, expected):
    assert to_iso_date(text) == expected


@pytest.mark.parametrize(
    "text,code", [("€", "EUR"), ("euros", "EUR"), ("DH", "MAD"), ("درهم", "MAD"), ("mad", "MAD")]
)
def test_currencies(text, code):
    assert currency_fmt(text) == currency_fmt(code) is not None
    assert currency_fmt("credits") is None


def test_a_price_written_in_french_keeps_its_value():
    entry = {"name": "Netflix", "amount": "13,49 €", "next_renewal": "5 janvier 2027"}
    params = coerce_subscription_tracker_params({"subscriptions": [entry], "currency": "€"})
    (row,) = params["subscriptions"]
    assert (row["amount"], row["next_renewal"]) == (13.49, "2027-01-05")


@pytest.mark.parametrize(
    "text,expected",
    [
        ("AED", '#,##0.00" AED"'),
        ("tnd", '#,##0.000" TND"'),
        ("FCFA", '#,##0" XOF"'),
        ("ريال سعودي", '#,##0.00" SAR"'),
        ("درهم", '#,##0.00" DH"'),
        ("XYZ", None),
    ],
)
def test_other_currencies_keep_their_name(text, expected):
    assert currency_fmt(text) == expected


def test_the_day_comes_first_in_french_and_arabic_dates():
    params = {"tasks": [{"due": "05/03/2026"}, {"due": "٠٥/٠٣/٢٠٢٦"}], "notes": ["03/2026"]}
    assert read_day_first(params) == {
        "tasks": [{"due": "2026-03-05"}, {"due": "2026-03-05"}],
        "notes": ["03/2026"],
    }
    # Already clear, or impossible.
    assert read_day_first("2026-03-05") == "2026-03-05"
    assert read_day_first("03/31/2026") == "03/31/2026"


@pytest.mark.parametrize(
    "day,meal,row,slot",
    [
        ("Lundi", "Petit déjeuner", 0, "Breakfast"),
        ("mercredi", "déjeuner", 2, "Lunch"),
        ("Dimanche", "Dîner", 6, "Dinner"),
        ("الإثنين", "الفطور", 0, "Breakfast"),
        ("الأحد", "العشاء", 6, "Dinner"),
        ("Tue", "lunch", 1, "Lunch"),
    ],
)
def test_french_and_arabic_meals_are_planned(day, meal, row, slot):
    params = coerce_meal_planner_params({"meals": [{"day": day, "meal": meal, "dish": "Soup"}]})
    assert params["grid"][row][MEALS.index(slot)] == "Soup"


def test_units_are_not_replaced_by_pieces():
    names = ["cups", "grammes", "pièces", "Kilo", "boîte", None]
    spec = build_meal_planner_spec(
        {"shopping_list": [{"item": f"Item {i}", "unit": name} for i, name in enumerate(names)]}
    )
    shopping = spec["sheets"][1]
    rows = shopping["tables"][0]["rows"][: len(names)]
    assert [row[2] for row in rows] == ["cups", "g", "pcs", "kg", "boîte", "pcs"]
    (units,) = [rule["values"] for rule in shopping["data_validation"]]
    assert {"cups", "boîte", "g"} <= set(units) and len(units) == len(set(units))


@pytest.mark.parametrize(
    "text,amount",
    [
        ("90 x 4", 360),
        ("4 nights x 90 €", 360),
        ("3 × 45,50 DH", 136.5),
        ("1 200 X 2", 2400),
        ("$1.2k * 3", 3600),
        ("4 @ 90", 360),
        ("٤ × ٩٠", 360),
        ("2 x 3 x 10", 60),
        ("120 €", 120),
        (75, 75),
        ("1000 x 10%", None),
        ("90 - 120", None),
        ("4 boxes 90", None),
        ("x 90", 90),
        ("", None),
        (None, None),
    ],
)
def test_amounts_written_as_a_multiplication(text, amount):
    assert to_amount(text) == amount

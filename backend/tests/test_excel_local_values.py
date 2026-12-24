"""Numbers, dates and currencies that a model writes the French or Arabic way."""

import pytest

from app.services.patterns.subscription_tracker import coerce_subscription_tracker_params
from app.services.patterns.utils import currency_fmt, to_iso_date, to_number, to_rate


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

"""Figures are compared by value, in whichever language they are written."""

import pytest

from app.services.artifacts.figures import unsupported_figures


@pytest.mark.parametrize(
    "written,source",
    [
        ("1 200,50 €", "It costs 1,200.50 euros"),
        ("3 000 heures", "3000 hours"),
        ("3\u202f000 heures", "3,000 hours"),
        ("3000 heures", "3 000 heures"),
        ("13,49 €", "$13.49"),
        ("12,5 %", "12.5%"),
        ("12,50 %", "12.5%"),
        ("1.200.000 habitants", "1,200,000 people"),
        ("٣٠٠٠ ساعة", "3000 hours"),
        ("12.5 ساعة", "١٢٫٥ ساعة"),
        ("٥٠٪", "50%"),
        ("2,5 millions", "2.5 million"),
        ("4 milliards", "4 billion"),
        ("de 10 000 à 15 000 €", "10,000 to 15,000"),
        ("Une hausse de 25 % : de 1 000 à 1 250 €", "from 1000 to 1250"),
        # Two cells of a table, or a year before a number.
        ("12 personnes, 345 euros", "| 12 345 |"),
        ("En 2024 300 personnes", "In 2024, 300 people"),
    ],
)
def test_same_value_is_supported(written, source):
    assert unsupported_figures([("p", written)], source) == []


@pytest.mark.parametrize(
    "written,shown",
    [
        ("Prix : 1 200,50 € par mois", "1 200,50 €"),
        ("Environ 3 500 heures", "3 500"),
        ("Une hausse de 12,5 %", "12,5 %"),
        ("٧٥٠٠ درهم", "٧٥٠٠"),
        ("4 milliards", "4 milliards"),
        ("$1,200.50 a month", "$1,200.50"),
        ("Between 1,200 and 90", "1,200"),
    ],
)
def test_other_figures_are_shown_as_written(written, shown):
    # 1349 is not 13.49, nor 500 the end of 3 500.
    assert unsupported_figures([("p", written)], "1349, 500, 90 and 3")[0] == f"{shown} (p)"


def test_lists_of_numbers_stay_apart():
    assert unsupported_figures([("p", "13,49 €")], "1349") == ["13,49 € (p)"]
    assert unsupported_figures([("p", "pages 10,20,30")], "10,20,30") == []


def test_identifiers_are_not_figures():
    text = "See [2406.15736v2](http://arxiv.org/abs/2406.15736) and version 12.4.1 of 2026."
    assert unsupported_figures([("p", text)], "in 2026") == []

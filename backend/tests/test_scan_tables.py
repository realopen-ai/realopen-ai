"""The rows of a scanned table stay together, or its text is left as it was read."""

import pytest

from app.services.documents.scan_tables import Line, arrange

NAMES = ["Product", "Lamp", "Chair", "Low table", "Carpet"]
PRICES = ["Price", "40 EUR", "85 EUR", "210 EUR", "1,250 EUR"]
SHOPS = ["Shop", "Atlas", "Rif Wood", "Atlas", "Medina"]


def _column(texts, left, pitch=40, top=100, shift=0.0, slope=0.0):
    return [
        Line(text, left, round(top + row * pitch + shift), 12 * len(text), 20, slope)
        for row, text in enumerate(texts)
        if text
    ]


def _title(slope=0.0):
    return Line("The prices of our shop for the whole season", 0, 20, 600, 22, slope)


TABLE = """| Product | Price | Shop |
| --- | --- | --- |
| Lamp | 40 EUR | Atlas |
| Chair | 85 EUR | Rif Wood |
| Low table | 210 EUR | Atlas |
| Carpet | 1,250 EUR | Medina |"""


def test_columns_become_rows():
    lines = [_title(), *_column(NAMES, 0), *_column(PRICES, 200), *_column(SHOPS, 400)]
    assert arrange(lines) == f"{_title().text}\n{TABLE}"


def test_an_empty_cell_stays_empty():
    prices = ["Price", "40 EUR", "", "210 EUR", "15 EUR"]
    text = arrange([*_column(NAMES, 0), *_column(prices, 200), *_column(SHOPS, 400)])
    assert "| Chair |  | Rif Wood |" in text


def test_a_tilted_page_is_straightened():
    slope = 0.05  # the last column is half a row lower than the first
    lines = [
        _title(slope),
        *_column(NAMES, 0),
        *_column(PRICES, 200, shift=200 * slope),
        *_column(SHOPS, 400, shift=400 * slope),
    ]
    assert TABLE in arrange(lines)


@pytest.mark.parametrize("shift", [14, 18, 22, 26])
def test_an_unclear_row_leaves_the_text_as_it_was(shift):
    lines = [*_column(NAMES, 0), *_column(PRICES, 200, shift=shift)]
    assert arrange(lines) == "\n".join(line.text for line in lines)


def test_text_in_two_columns_is_not_mixed():
    left = ["Rest and drink enough", "Avoid the sun", "Call after 3 days", "Sleep well"]
    right = ["Take it with water", "Never on an empty stomach", "Keep it cold", "Ask first"]
    lines = [*_column(left, 0), *_column(right, 500)]
    assert arrange(lines) == "\n".join([*left, *right])


def test_a_cell_on_two_lines_is_joined():
    lines = []
    for row, (name, price) in enumerate(
        [("Lamp of", "40 EUR"), ("Chair of", "85 EUR"), ("Bed of", "9 EUR")]
    ):
        top = 100 + row * 80
        lines += [Line(name, 0, top, 100, 20), Line("solid wood", 0, top + 24, 120, 20)]
        lines += [Line(price, 300, top, 80, 20)]
    assert arrange(lines).splitlines()[2:] == [
        "| Chair of solid wood | 85 EUR |",
        "| Bed of solid wood | 9 EUR |",
    ]


def test_labels_beside_the_table_stay_outside():
    label = Line("Fig. 2", 700, 180, 70, 20)
    lines = [*_column(NAMES, 0), *_column(PRICES, 200), *_column(SHOPS, 400), label]
    assert arrange(lines) == f"{TABLE}\nFig. 2"


def test_arabic_tables_start_from_the_right():
    names = ["المنتج", "مصباح", "كرسي", "سجادة"]
    prices = ["الثمن", "40", "85", "150"]
    text = arrange([*_column(prices, 0), *_column(names, 300)])
    assert "| مصباح | 40 |" in text


def test_nothing_and_a_single_line():
    assert arrange([]) == ""
    assert arrange([_title()]) == _title().text

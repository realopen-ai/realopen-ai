"""The rows of a scanned table stay together, or its text is left as it was read."""

import pytest

from app.services.documents.scan_tables import Line, arrange, arrange_words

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


def _words(texts, lefts, top, slope=0.0, height=20):
    """One line of a page, word by word."""
    line = []
    for text, left in zip(texts, lefts):
        for word in text.split():
            line.append(Line(word, left, round(top + left * slope), 10 * len(word), height))
            left += 10 * len(word) + 8
    return line


@pytest.mark.parametrize("slope", [0.0, 0.03, -0.03])
def test_rows_read_as_one_line_are_cut_at_the_columns(slope):
    lines = [_words([_title().text], [0], 20, slope)]
    for index, row in enumerate(zip(NAMES, PRICES, SHOPS)):
        lines.append(_words(row, (0, 200, 400), 100 + 40 * index, slope))
    assert arrange_words(lines) == f"{_title().text}\n{TABLE}"


def test_columns_read_word_by_word_become_rows():
    lines = [_words([_title(0.03).text], [0], 20, 0.03)]
    for texts, left in ((NAMES, 0), (PRICES, 200), (SHOPS, 400)):
        for index, text in enumerate(texts):
            lines.append(_words([text], [left], 100 + 40 * index, 0.03))
    assert TABLE in arrange_words(lines)


def test_the_strokes_of_a_table_are_left_out():
    lines = []
    for index, row in enumerate(zip(NAMES, PRICES, SHOPS)):
        line = _words(row, (0, 200, 400), 100 + 40 * index)
        line.insert(1, Line("|", 150, 95 + 40 * index, 3, 40))
        lines.append(line)
        lines.append([Line("lr", 340, 118 + 40 * index, 12, 40, confidence=35.0)])
    assert arrange_words(lines) == TABLE


def test_a_short_word_of_the_usual_height_is_kept():
    prices = ["Price", "40 EUR", "no", "210 EUR", "15 EUR"]
    lines = [
        [word._replace(confidence=20.0) for word in _words(row, (0, 200, 400), 100 + 40 * index)]
        for index, row in enumerate(zip(NAMES, prices, SHOPS))
    ]
    assert "| Chair | no | Rif Wood |" in arrange_words(lines)


def test_text_without_a_table_keeps_every_sign():
    lines = [_words(["a | b"], [0], 0), _words(["left", "right"], [0, 300], 40), []]
    assert arrange_words(lines) == "a | b\nleft right\n"
    assert arrange_words([]) == ""


def test_arabic_words_keep_their_order():
    rows = [("السعر", "المنتج"), ("40", "مصباح كبير"), ("85", "كرسي خشب"), ("20", "طاولة")]
    lines = []
    for index, (price, name) in enumerate(rows):
        first, *rest = name.split()
        line = [Line(first, 400, 100 + 40 * index, 60, 20)]
        line += [Line(word, 330, 100 + 40 * index, 60, 20) for word in rest]
        lines.append([*line, Line(price, 100, 100 + 40 * index, 40, 20)])
    assert "| مصباح كبير | 40 |" in arrange_words(lines)


def test_a_table_of_contents_stays_plain():
    titles = [f"{number}. Chapter about {name}" for number, name in enumerate(NAMES, 1)]
    pages = ["12", "18", "25", "31", "40"]
    text = arrange([*_column(titles, 0), *_column(pages, 600)])
    assert text.splitlines() == [f"{title} {page}" for title, page in zip(titles, pages)]


def test_a_word_like_a_stroke_is_kept_outside_the_table():
    marker = [Line("CA", 0, 600, 30, 34, confidence=40.0), Line("125", 40, 600, 40, 20)]
    alone = [Line("Cs", 0, 700, 30, 34, confidence=40.0)]
    rows = [
        _words(row, (0, 200, 400), 100 + 40 * index)
        for index, row in enumerate(zip(NAMES, PRICES, SHOPS))
    ]
    assert arrange_words([*rows, marker, alone]) == f"{TABLE}\nCA 125\nCs"


def test_rows_whose_number_was_not_read_are_not_merged():
    prices = ["Price", "", "", "210 EUR", "15 EUR"]
    # Little space between the rows, as with tall letters.
    text = arrange(
        [
            *_column(NAMES, 0, pitch=30),
            *_column(prices, 200, pitch=30),
            *_column(SHOPS, 400, pitch=30),
        ]
    )
    assert "| Lamp |  | Atlas |" in text
    assert "| Low table | 210 EUR | Atlas |" in text

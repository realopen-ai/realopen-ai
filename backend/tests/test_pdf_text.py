"""PDF pages are read in reading order, in every language, with their tables."""

import gc
import weakref

import pymupdf
import pytest

from app.services.documents import pdf_text
from app.services.documents.pdf_text import (
    _Char,
    _order_arabic,
    _order_cell_line,
    pdf_pages,
)
from app.services.documents.formats import extract_content

STYLE = "td, th {border: 1px solid black; padding: 4px}"
TABLE_LINES = [
    "| City | Sales | Note |",
    "| --- | --- | --- |",
    "| Rabat | 1 200 | a\\|b |",
    "| Fes |  | none |",
]


def _pdf(change=None, *pages: str) -> bytes:
    with pymupdf.open() as document:
        for html in pages:
            page = document.new_page()
            page.insert_htmlbox(pymupdf.Rect(60, 60, 540, 780), html, css=STYLE)
        if change:
            change(document)
        return document.tobytes()


def _ruled(document) -> None:
    """Draw a table with lines, like office programs do."""
    page = document[0]
    for x in (60, 160, 260, 360):
        page.draw_line((x, 60), (x, 120))
    for y in (60, 80, 100, 120):
        page.draw_line((60, y), (360, y))
    rows = [("City", "Sales", "Note"), ("Rabat", "1 200", "a|b"), ("Fes", "", "none")]
    for row, texts in enumerate(rows):
        for column, text in enumerate(texts):
            page.insert_text((64 + column * 100, 74 + row * 20), text)
    page.insert_text((60, 150), "After")


def test_arabic_is_in_reading_order():
    text = pdf_pages(_pdf(None, '<p dir="rtl">هذا نص عربي 1250 مع English في نص</p>'))[0]
    assert " ".join(text.split()) == "هذا نص عربي 1250 مع English في نص"


def _letters(text: str, *places: int) -> list:
    return [_Char(letter, (x, 0, x + 5, 10)) for letter, x in zip(text, places)]


@pytest.mark.parametrize(
    "stored,places,word",
    [
        ("سلام", (40, 30, 20, 10), "سلام"),
        ("ملاس", (10, 20, 20, 40), "سلام"),  # last letter first, with "لا" as one shape
        ("سالم", (40, 20, 20, 10), "سلام"),  # "لا" as one shape, stored in reverse
        ("سلام", (40, 20, 20, 10), "سلام"),  # "لا" as one shape, stored in order
        ("اهلل", (40, 10, 10, 10), "الله"),
        ("للها", (10, 10, 10, 40), "الله"),
        ("abc", (10, 20, 30), "abc"),
    ],
)
def test_arabic_letters_follow_their_place(stored, places, word):
    chars = _order_arabic(_letters(stored, *places))
    assert "".join(char.text for char in chars) == word


def test_columns_are_read_one_after_the_other():
    def columns(document):
        for x, name in ((60, "left"), (320, "right")):
            for line in range(6):
                document[0].insert_text((x, 80 + line * 16), f"{name} column line {line}")

    lines = pdf_pages(_pdf(columns, ""))[0].split("\n")
    assert lines == [f"{name} column line {i}" for name in ("left", "right") for i in range(6)]


def test_an_empty_table_cell_keeps_its_place():
    lines = pdf_pages(_pdf(_ruled, ""))[0].split("\n")
    assert [line for line in lines if line] == [*TABLE_LINES, "After"]
    assert lines[-2] == ""  # the text after a table is not one more row


def test_a_table_on_a_cropped_page():
    def cropped(document):
        _ruled(document)
        document[0].set_cropbox(pymupdf.Rect(30, 40, 500, 700))

    assert "| Fes |  | none |" in pdf_pages(_pdf(cropped, ""))[0]


def test_a_table_on_a_page_that_starts_elsewhere():
    def moved(document):
        _ruled(document)
        document[0].set_mediabox(pymupdf.Rect(-20, -30, 600, 860))

    assert "| Fes |  | none |" in pdf_pages(_pdf(moved, ""))[0]


def test_a_turned_page_keeps_its_words():
    def turned(document):
        _ruled(document)
        document[0].set_rotation(90)

    words = pdf_pages(_pdf(turned, ""))[0].split()
    assert {"City", "Rabat", "none", "After"} <= set(words)


def test_a_box_around_text_is_not_a_table():
    def boxed(document):
        page = document[0]
        for rect in ((60, 60, 300, 300), (300, 60, 540, 300), (60, 300, 540, 500)):
            page.draw_rect(pymupdf.Rect(*rect))
        page.insert_textbox(pymupdf.Rect(65, 65, 295, 295), "word " * 150, fontsize=8)
        page.insert_text((310, 80), "Side")
        page.insert_text((70, 320), "Under")

    text = pdf_pages(_pdf(boxed, ""))[0]
    assert "|" not in text
    assert text.split().count("word") == 150 and "Side" in text and "Under" in text


def test_page_numbers_stay_right_after_an_empty_page():
    assert pdf_pages(_pdf(None, "<p>One</p>", "", "<p>Three</p>")) == ["One", "", "Three"]


def test_text_is_kept_when_tables_cannot_be_read(monkeypatch):
    def broken(page):
        raise ValueError("damaged")

    monkeypatch.setattr(pdf_text, "_find_tables", broken)
    assert pdf_pages(_pdf(None, "<p>Kept</p>")) == ["Kept"]


def test_the_older_readers_take_over(monkeypatch):
    def broken(buf):
        raise ValueError("cannot open")

    monkeypatch.setattr("app.services.documents.formats.pdf_pages", broken)
    assert extract_content(_pdf(None, "<p>Kept</p>"), "a.pdf").pages[0].text.strip() == "Kept"


def test_a_broken_file_is_an_error():
    with pytest.raises(Exception):
        extract_content(b"not a pdf", "a.pdf")


def test_tables_are_only_searched_on_pages_with_lines(monkeypatch):
    document = pymupdf.open()
    document.new_page().insert_text((50, 50), "Only words here")
    page = document.new_page()
    # One single drawing can hold the whole grid.
    grid = page.new_shape()
    for x in (50, 150, 250):
        grid.draw_line((x, 50), (x, 110))
    for y in (50, 80, 110):
        grid.draw_line((50, y), (250, y))
    grid.finish()
    grid.commit()
    for x, y, text in [(60, 70, "Item"), (160, 70, "Price"), (60, 100, "Tea"), (160, 100, "4")]:
        page.insert_text((x, y), text)
    searched = []
    find = pdf_text._find_tables
    monkeypatch.setattr(
        pdf_text, "_find_tables", lambda page: searched.append(page.page_number) or find(page)
    )
    first, second = pdf_text.pdf_pages(document.tobytes())
    assert searched == [2]
    assert first == "Only words here"
    assert second.splitlines() == ["| Item | Price |", "| --- | --- |", "| Tea | 4 |"]


def test_filled_form_fields_are_read():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), "Name:")
        field = pymupdf.Widget()
        field.field_name = "name"
        field.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        field.rect = pymupdf.Rect(100, 35, 300, 55)
        field.field_value = "Amina Diallo"
        page.add_widget(field)
        text = pdf_pages(document.tobytes())[0]
    assert "Name:" in text
    assert text.count("Amina Diallo") == 1


@pytest.mark.parametrize("page_rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("text_rotation", [0, 90, 180, 270])
def test_lines_keep_their_order_however_the_page_is_turned(text_rotation, page_rotation):
    lines = ["First line", "Second line", "Third line", "Fourth line"]
    with pymupdf.open() as document:
        page = document.new_page(width=600, height=800)
        for number, line in enumerate(lines):
            down = 80 + number * 20
            place = {
                0: (60, down),
                90: (down, 740),
                180: (540, 800 - down),
                270: (600 - down, 60),
            }[text_rotation]
            page.insert_text(place, line, rotate=text_rotation)
        page.set_rotation(page_rotation)
        assert pdf_pages(document.tobytes())[0].splitlines() == lines


def test_only_one_page_is_kept_in_memory(monkeypatch):
    """The letters of a whole book take more memory than a small computer has."""
    alive, most = weakref.WeakSet(), 0

    class Letters(list):
        __hash__ = object.__hash__

    def order(chars):
        nonlocal most
        letters = Letters(chars)
        alive.add(letters)
        gc.collect()
        most = max(most, len(alive))
        return letters

    monkeypatch.setattr(pdf_text, "_order_arabic", order)
    pages = pdf_pages(_pdf(None, *(f"<p>Page {number}</p>" for number in range(6))))
    assert pages == [f"Page {number}" for number in range(6)]
    assert most <= 2


def test_a_long_file_is_opened_again_without_losing_a_page(monkeypatch):
    """Both readers keep all they have read, gigabytes for a scanned book."""
    import pdfplumber

    with pymupdf.open() as pdf:
        for number in range(7):
            page = pdf.new_page()
            for row in range(3):
                for column in range(2):
                    cell = pymupdf.Rect(0, 0, 100, 30) + (
                        50 + 100 * column,
                        50 + 30 * row,
                        50 + 100 * column,
                        50 + 30 * row,
                    )
                    page.draw_rect(cell)
                    page.insert_text(cell.tl + (5, 20), f"p{number}r{row}c{column}")
        data = pdf.tobytes()
    whole = pdf_text.pdf_pages(data)
    assert [f"p{number}r2c1" in text for number, text in enumerate(whole)] == [True] * 7

    opened = []
    open_file = pdfplumber.open
    monkeypatch.setattr(pdfplumber, "open", lambda file: opened.append(1) or open_file(file))
    monkeypatch.setattr(pdf_text, "_PAGES_AT_ONCE", 3)
    assert pdf_text.pdf_pages(data) == whole
    assert len(opened) == 3


def _placed(shown: str, order: list[int]) -> list[_Char]:
    """Letters as they stand from left to right, given in the order PDFium found them."""
    chars = [_Char(text, (10.0 * at, 0, 10.0 * at + 9, 10)) for at, text in enumerate(shown)]
    return [chars[index] for index in order]


def _read(chars: list[_Char]) -> str:
    return "".join(char.text for char in _order_cell_line(chars)).strip()


def test_cells_of_a_line_read_in_the_wrong_direction():
    # French, found from right to left word by word.
    shown = "Facture n°:"
    assert _read(_placed(shown, [10, 9, 8, 7, 0, 1, 2, 3, 4, 5, 6])) == "Facture n°:"
    assert _read(_placed("Nom/Ville:", [9, 4, 5, 6, 7, 8, 3, 0, 1, 2])) == "Nom/Ville:"
    # Arabic, found from left to right word by word. It stands reversed on the page.
    word = "رقم الفاتورة:"
    shown = word[::-1]
    letters = list(range(len(shown)))
    found = [0, *letters[8:0:-1], 9, *letters[:9:-1]]
    assert _read(_placed(shown, found)) == word


def test_a_cell_in_the_right_order_stays_as_it_is():
    for word in ("رقم الفاتورة:", "بتاريخ 12/03/2025 صباحا", "مُحَمَّد"):
        # Numbers run to the right inside Arabic.
        shown = word[::-1].replace("5202/30/21", "12/03/2025")
        order = sorted(range(len(shown)), reverse=True)
        if "12/03/2025" in shown:
            start = shown.index("12/03/2025")
            order[order.index(start + 9) : order.index(start) + 1] = range(start, start + 10)
        assert _read(_placed(shown, order)) == word
    for text in ("Total: 1 250,00 EUR", "1 250", "Rabat"):
        assert _read(_placed(text, list(range(len(text))))) == text
    both = _placed("ABمرحبا", [0, 1, 6, 5, 4, 3, 2])
    assert _order_cell_line(both) == both  # the direction of the line counts


def test_a_table_with_french_and_arabic_sides():
    def cell(text, side):
        return f'<td dir="{side}">{text}</td>'

    rows = [("Numéro de facture:", "1250", "رقم بيت"), ("Nom/Ville:", "77", "اسم بيت")]
    html = "".join(f"<tr>{cell(a, 'ltr')}{cell(n, 'ltr')}{cell(b, 'rtl')}</tr>" for a, n, b in rows)
    text = pdf_pages(_pdf(None, f"<table>{html}</table>"))[0]
    for french, number, arabic in rows:
        assert f"| {french} | {number} | {arabic} |" in text

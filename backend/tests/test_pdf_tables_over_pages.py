"""A table that goes on over several pages keeps its column names on each of them."""

import pymupdf

from app.services.documents.pdf_text import pdf_pages

HEAD = ["Product", "Price", "Stock"]
HEADER = "| Product | Price | Stock |"


def _row(number, stock=True):
    return [f"Lamp {number}", f"{number * 10} EUR", str(number) if stock else ""]


def _pdf(*pages, columns=(60, 200, 320, 420)):
    """Each page: lines above, the rows of a table, lines below."""
    document = pymupdf.open()
    for above, rows, below in pages:
        page, y = document.new_page(), 60
        for line in above:
            page.insert_text((60, y), line)
            y += 20
        for row in rows:
            for index, cell in enumerate(row):
                box = pymupdf.Rect(columns[index], y, columns[index + 1], y + 22)
                page.draw_rect(box)
                page.insert_text((box.x0 + 4, y + 15), cell)
            y += 22
        for index, line in enumerate(below):
            page.insert_text((60, y + 30 + 20 * index), line)
    return document.tobytes()


def test_the_next_pages_get_the_column_names():
    pages = pdf_pages(
        _pdf(
            ([], [HEAD, _row(1), _row(2)], []),
            ([], [_row(3), _row(4)], []),
            ([], [_row(5)], []),  # one row alone is still a part of the table
        )
    )
    assert pages[1].splitlines() == [
        HEADER,
        "| --- | --- | --- |",
        "| Lamp 3 | 30 EUR | 3 |",
        "| Lamp 4 | 40 EUR | 4 |",
    ]
    assert pages[2].splitlines() == [HEADER, "| --- | --- | --- |", "| Lamp 5 | 50 EUR | 5 |"]


def test_repeated_lines_of_a_page_do_not_end_the_table():
    pages = pdf_pages(
        _pdf(
            (["The shop", "Our prices"], [HEAD, _row(1), _row(2)], ["Page 1 of 2"]),
            (["The shop"], [_row(3), _row(4)], ["Page 2 of 2"]),
        )
    )
    assert pages[1].startswith("The shop\n\n" + HEADER)


def test_a_column_that_is_empty_on_the_next_page_stays():
    pages = pdf_pages(
        _pdf(
            ([], [HEAD, _row(1), _row(2)], []),
            ([], [_row(3, stock=False), _row(4, stock=False)], []),
        )
    )
    assert "| Lamp 3 | 30 EUR |  |" in pages[1]


def test_names_written_on_each_page_are_not_doubled():
    page = ([], [HEAD, _row(1), _row(2)], [])
    assert pdf_pages(_pdf(page, page))[1].count(HEADER) == 1


def test_another_table_keeps_its_own_names():
    other = ["Colour", "Weight", "Year"]
    pages = pdf_pages(_pdf(([], [HEAD, _row(1), _row(2)], []), ([], [other, _row(3), _row(4)], [])))
    assert pages[1].startswith("| Colour | Weight | Year |")
    assert HEADER not in pages[1]


def test_a_new_title_or_text_ends_the_table():
    first = ([], [HEAD, _row(1), _row(2)], [])
    titled = (["Returned goods"], [_row(3), _row(4)], [])
    assert HEADER not in pdf_pages(_pdf(first, titled))[1]
    closed = ([], [HEAD, _row(1), _row(2)], ["All prices include taxes."])
    assert HEADER not in pdf_pages(_pdf(closed, ([], [_row(3), _row(4)], [])))[1]


def test_other_columns_are_another_table():
    first = pymupdf.open(stream=_pdf(([], [HEAD, _row(1), _row(2)], [])))
    first.insert_pdf(
        pymupdf.open(stream=_pdf(([], [_row(3), _row(4)], []), columns=(60, 150, 320, 420)))
    )
    assert HEADER not in pdf_pages(first.tobytes())[1]


def test_a_table_without_names_gives_none():
    pages = pdf_pages(_pdf(([], [_row(1), _row(2)], []), ([], [_row(3), _row(4)], [])))
    assert "Lamp 1" not in pages[1]


def test_a_row_without_a_number_in_one_column_is_not_taken_for_the_names():
    # Most addresses hold a number, but not the first of the second page.
    names = ["Shop", "Code", "Address"]
    rows = [["Atlas", f"13.0{n}", f"{n} Main Street"] for n in range(1, 6)]
    rows[2][2] = "Old Market"
    pages = pdf_pages(_pdf(([], [names, *rows[:2]], []), ([], rows[2:], []), ([], rows[:3], [])))
    assert all(page.startswith("| Shop | Code | Address |") for page in pages)


def test_years_can_name_columns():
    names = ["Product", "2024", "2025"]
    pages = pdf_pages(_pdf(([], [names, _row(1), _row(2)], []), ([], [_row(3), _row(4)], [])))
    assert pages[1].startswith("| Product | 2024 | 2025 |")

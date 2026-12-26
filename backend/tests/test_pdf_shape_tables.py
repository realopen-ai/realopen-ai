"""Tables whose cells are drawn as shapes, not as lines or rectangles."""

import pymupdf
import pytest

from app.services.documents.pdf_text import pdf_pages

ROWS = [
    ["Product", "Price", "Stock"],
    ["Lamp", "40", "12"],
    ["Chair", "85", ""],
    ["Carpet", "150", "7"],
]


def _pdf(boxes: bool) -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((60, 60), "The prices of this season.")
        for number, row in enumerate(ROWS):
            for column, text in enumerate(row):
                x, y = 60 + 120 * column, 90 + 24 * number
                page.insert_text((x + 5, y + 16), text)
                if boxes:
                    page.draw_rect(pymupdf.Rect(x, y, x + 120, y + 24))
        return document.tobytes()


def test_a_table_drawn_with_shapes_keeps_its_cells():
    text = pdf_pages(_pdf(boxes=True))[0]
    assert "| Product | Price | Stock |" in text
    assert "| Chair | 85 |  |" in text


def test_a_page_without_drawings_is_not_searched(monkeypatch):
    monkeypatch.setattr(
        "app.services.documents.pdf_text._find_tables",
        lambda _: pytest.fail("looked for a table"),
    )
    assert "Chair" in pdf_pages(_pdf(boxes=False))[0]

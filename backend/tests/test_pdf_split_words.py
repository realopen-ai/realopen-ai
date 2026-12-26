"""A word split at the end of a line is written whole, as elsewhere in the document."""

import pymupdf

from app.services.documents.pdf_text import pdf_pages


def _read(*pages):
    document = pymupdf.open()
    for lines in pages:
        page = document.new_page()
        for index, line in enumerate(lines):
            page.insert_text((60, 80 + 16 * index), line)
    return pdf_pages(document.tobytes())


def test_a_word_that_stands_whole_elsewhere_is_joined():
    first, _ = _read(["The research uses compu-", "tational methods."], ["Computational biology"])
    assert "uses computational methods" in first


def test_a_real_hyphen_stays():
    first, _ = _read(["This is a long-", "term plan."], ["Our long-term plan. A longterm typo."])
    assert "a long-term plan" in first


def test_an_unknown_word_keeps_its_hyphen():
    (text,) = _read(["It moves ele-", "gantly through a well-known room."])
    assert "ele-gantly" in text and "well-known" in text


def test_no_mark_is_left():
    pages = _read(["Room 12-", "14 and compu-", "", "Next"], ["-", "end-"])
    assert not any("\x02" in page or "\ufffe" in page for page in pages)

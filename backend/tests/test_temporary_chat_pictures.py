"""Temporary chats read the words inside the pictures of attached files."""

import asyncio

import pytest

from app.services.chat import temporary
from app.services.documents.formats import ExtractedImage, ExtractedPage, ExtractionResult


def _read(monkeypatch, texts, images, methods=None, reader=None):
    pages = [ExtractedPage(page_number=n, text=text) for n, text in enumerate(texts, 1)]
    pictures = [ExtractedImage(page_number=n, image_bytes=data) for n, data in images]
    sections = [
        {"page": n, "method": (methods or {}).get(n, "native")} for n in range(1, len(texts) + 1)
    ]

    async def extract(*_, **__):
        return ExtractionResult(pages=pages, images=pictures, mime_type=""), {"sections": sections}

    async def text_in_picture(data):
        return data.decode()

    monkeypatch.setattr(temporary, "extract", extract)
    monkeypatch.setattr(temporary.rag, "text_in_picture", reader or text_in_picture)
    return asyncio.run(temporary._read_pages(b"data", "file.pdf"))


def test_the_words_of_a_picture_join_their_page_in_order(monkeypatch):
    pages = _read(monkeypatch, ["One", "Two"], [(2, b"Pump"), (2, b"Valve open"), (1, b"")])
    assert pages[0].text == "One"
    assert pages[1].text == "Two\n\nText in an image:\nPump\n\nText in an image:\nValve open"


def test_a_page_without_text_gets_the_words_of_its_picture(monkeypatch):
    assert _read(monkeypatch, [""], [(1, b"Budget")])[0].text == "Text in an image:\nBudget"


def test_scanned_pages_are_not_read_twice(monkeypatch):
    pages = _read(monkeypatch, ["Pump", "Two"], [(1, b"Pump"), (2, b"Valve")], {1: "ocr"})
    assert pages[0].text == "Pump"
    assert "Valve" in pages[1].text


def test_slow_pictures_do_not_hold_up_the_answer(monkeypatch):
    monkeypatch.setattr(temporary, "PICTURE_SECONDS", 0.05)

    async def slow(data):
        await asyncio.sleep(0 if data == b"the largest one" else 5)
        return data.decode()

    pages = _read(monkeypatch, ["One"], [(1, b"small"), (1, b"the largest one")], reader=slow)
    assert pages[0].text == "One\n\nText in an image:\nthe largest one"


@pytest.mark.parametrize("texts", [[], ["One"]])
def test_a_picture_without_a_page_is_left_out(monkeypatch, texts):
    pages = _read(monkeypatch, texts, [(7, b"Lost")])
    assert [page.text for page in pages] == texts

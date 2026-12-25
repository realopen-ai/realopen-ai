"""Pages of a PDF that are pictures are read with OCR."""

import asyncio
import io

import fitz
import pytest
from PIL import Image

from app.services.documents import extraction, ocr

FOOTER = "Page 1 of 3 - Confidential - Scanned with OfficeScan"
PARAGRAPH = "The monthly rent is 950 euros and the deposit is two months."


def _pdf(*pages):
    """Pages as (text, covered by an image)."""
    buffer = io.BytesIO()
    Image.new("RGB", (60, 80), "white").save(buffer, "PNG")
    with fitz.open() as pdf:
        for text, picture in pages:
            page = pdf.new_page()
            if picture:
                page.insert_image(page.rect, stream=buffer.getvalue(), keep_proportion=False)
            if text:
                page.insert_text((40, 60), text, fontsize=9)
        return pdf.tobytes()


def _reads(monkeypatch, text, confidence=95):
    calls = []

    async def recognize(image, language="eng", *, engine=None):
        calls.append(language)
        await asyncio.sleep(0)
        words = [{"text": word, "confidence": confidence, "box": []} for word in text.split()]
        return ocr.OCRResult(text, "fake", language, words)

    monkeypatch.setattr(ocr, "recognize", recognize)
    return calls


async def _sections(*pages, **options):
    _, snapshot = await extraction.extract(_pdf(*pages), "a.pdf", "eng", **options)
    return snapshot


@pytest.mark.asyncio
async def test_a_scan_with_a_printed_footer_is_read(monkeypatch):
    _reads(monkeypatch, PARAGRAPH)
    [section] = (await _sections((FOOTER, True)))["sections"]
    assert section["content"] == f"{PARAGRAPH}\n{FOOTER}"
    assert section["method"] == "ocr"


@pytest.mark.asyncio
async def test_a_photo_behind_the_text_changes_nothing(monkeypatch):
    _reads(monkeypatch, "Ww iil ~~ oO0 lI| xXx vVv zZz aaA bBb cCc dDd eEe fFf", confidence=20)
    [section] = (await _sections((FOOTER, True)))["sections"]
    assert (section["content"], section["method"]) == (FOOTER, "native")


@pytest.mark.asyncio
async def test_pages_with_text_are_not_sent_to_ocr(monkeypatch):
    calls = _reads(monkeypatch, PARAGRAPH)
    await _sections((FOOTER, False))
    assert calls == []


@pytest.mark.asyncio
async def test_progress_counts_the_scanned_pages(monkeypatch):
    _reads(monkeypatch, PARAGRAPH)
    seen = []
    snapshot = await _sections(*[("", True)] * 5, (FOOTER, False), progress=seen.append)
    assert seen == ["1/5", "2/5", "3/5", "4/5", "5/5"]
    assert [part["method"] for part in snapshot["sections"]] == ["ocr"] * 5 + ["native"]


@pytest.mark.asyncio
async def test_pages_that_could_not_be_read_say_so(monkeypatch):
    _reads(monkeypatch, PARAGRAPH)
    monkeypatch.setattr(extraction, "OCR_SECONDS", -1)
    snapshot = await _sections((FOOTER, False), ("", True), ("", False))
    texts = [part["content"] for part in snapshot["sections"]]
    # The last page is only empty.
    assert texts == [FOOTER, extraction.UNREAD, ""]
    assert len(snapshot["warnings"]) == 2


@pytest.mark.asyncio
async def test_a_file_without_any_readable_page_stays_empty(monkeypatch):
    monkeypatch.setattr(extraction, "OCR_SECONDS", -1)
    snapshot = await _sections(("", True), ("", True))
    assert [part["content"] for part in snapshot["sections"]] == ["", ""]

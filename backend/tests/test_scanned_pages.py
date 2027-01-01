"""Pages of a PDF that are pictures are read with OCR."""

import asyncio
import io
import re
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi import UploadFile
import fitz
import pytest
from PIL import Image

from app.services.chat import temporary
from app.services.documents import extraction, ocr
from app.services.documents.pdfium import open_pdf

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


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    """The same on every system: macOS has a better engine than the others."""
    engine = SimpleNamespace(rereads_scans=False, languages=lambda: {"eng"})
    monkeypatch.setattr(ocr, "default_engine", engine)
    return engine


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


@pytest.mark.asyncio
async def test_a_temporary_chat_reads_a_scan_and_counts_its_pages(monkeypatch):
    _reads(monkeypatch, PARAGRAPH)
    steps = []
    upload = UploadFile(io.BytesIO(_pdf(("", True), ("", True))), filename="lease.pdf")
    chat = temporary.TemporaryChat(uuid.uuid4())
    [added] = await chat.attach([(upload, False)], 0, progress=lambda *step: steps.append(step))
    assert [chunk.text for _, chunk in added.chunks] == [PARAGRAPH] * 2
    assert steps == [("lease.pdf", "1/2"), ("lease.pdf", "2/2")]


@pytest.mark.asyncio
async def test_a_temporary_chat_says_which_pages_were_not_read(monkeypatch):
    _reads(monkeypatch, PARAGRAPH)
    monkeypatch.setattr(temporary, "OCR_SECONDS", 0)
    upload = UploadFile(io.BytesIO(_pdf((PARAGRAPH, False), ("", True))), filename="lease.pdf")
    [added] = await temporary.TemporaryChat(uuid.uuid4()).attach([(upload, False)], 0)
    assert [chunk.text for _, chunk in added.chunks] == [PARAGRAPH, extraction.UNREAD]


@pytest.mark.asyncio
async def test_a_file_over_the_scan_limits_keeps_its_written_text(monkeypatch):
    async def too_big(*args, **options):
        raise ValueError("PDF exceeds 500-page extraction limit")

    monkeypatch.setattr(temporary, "extract", too_big)
    upload = UploadFile(io.BytesIO(_pdf((PARAGRAPH, False))), filename="book.pdf")
    [added] = await temporary.TemporaryChat(uuid.uuid4()).attach([(upload, False)], 0)
    assert added.chunks[0][1].text == PARAGRAPH


STORED = "Tbe montb1y r-nt is 95O eur0s and tbe depos1t is tw0 mont8s. " * 8


def _scan(text=STORED, *, hidden=True, pages=1, size=(600, 800)):
    """Pictures of pages, with text behind or on top of them."""
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, "JPEG")
    with fitz.open() as pdf:
        for _ in range(pages):
            page = pdf.new_page(width=600, height=800)
            page.insert_image(page.rect, stream=buffer.getvalue())
            page.insert_textbox(page.rect, text, fontsize=9, render_mode=3 if hidden else 0)
        return pdf.tobytes()


@pytest.mark.asyncio
async def test_a_better_engine_replaces_the_text_behind_a_scan(monkeypatch, engine):
    calls = _reads(monkeypatch, PARAGRAPH * 8)
    result, _ = await extraction.extract(_scan(), "a.pdf", "eng")
    assert result.pages[0].text.startswith("Tbe montb1y") and not calls

    engine.rereads_scans = True
    result, snapshot = await extraction.extract(_scan(), "a.pdf", "eng")
    assert result.pages[0].text == PARAGRAPH * 8
    assert snapshot["sections"][0]["method"] == "ocr"


@pytest.mark.asyncio
async def test_visible_text_on_a_picture_is_never_replaced(monkeypatch, engine):
    engine.rereads_scans = True
    calls = _reads(monkeypatch, PARAGRAPH * 8)
    result, _ = await extraction.extract(_scan(hidden=False), "a.pdf", "eng")
    assert result.pages[0].text.startswith("Tbe montb1y") and not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["little", "error", "late"])
async def test_the_text_behind_a_scan_is_kept_when_reading_fails(monkeypatch, engine, problem):
    engine.rereads_scans = True
    _reads(monkeypatch, "Tbe")
    if problem == "error":

        async def fail(*args, **options):
            raise RuntimeError("no engine")

        monkeypatch.setattr(ocr, "recognize", fail)
    if problem == "late":
        monkeypatch.setattr(extraction, "OCR_SECONDS", -1)
    result, snapshot = await extraction.extract(_scan(), "a.pdf", "eng")
    assert "Tbe montb1y" in result.pages[0].text
    assert extraction.UNREAD not in result.pages[0].text and not snapshot["warnings"]


@pytest.mark.asyncio
@pytest.mark.parametrize("arabic", [True, False])
async def test_arabic_is_looked_for_on_a_few_pages(monkeypatch, engine, arabic):
    engine.rereads_scans = True
    found = "تجتمع اللجنة كل يوم اثنين" if arabic else ""
    calls = []

    async def recognize(image, language="eng", *, engine=None):
        calls.append(language)
        return ocr.OCRResult(found if language == "ara" else PARAGRAPH * 8, "fake", language)

    monkeypatch.setattr(ocr, "recognize", recognize)
    await extraction.extract(_scan(pages=20), "a.pdf", "eng+fra+ara")
    assert calls[:5] == ["ara"] * 5
    assert calls[5:] == ["eng+fra+ara" if arabic else "eng+fra"] * 20


def test_the_scan_is_taken_from_the_file_as_it_is():
    def taken(file):
        with open_pdf(file) as pdf:
            return extraction._scanned_picture(pdf[0])

    scan = _scan(size=(1200, 1600))
    assert Image.open(io.BytesIO(taken(scan))).size == (1200, 1600)
    with fitz.open(stream=scan, filetype="pdf") as pdf:
        pdf[0].set_rotation(90)
        assert taken(pdf.tobytes()) is None
    assert taken(_scan(size=(600, 800))) is None  # drawn larger instead


@pytest.mark.asyncio
async def test_a_long_book_is_accepted_up_to_a_limit(monkeypatch):
    monkeypatch.setattr(extraction, "MAX_PDF_PAGES", 2)
    await extraction.extract(_scan(pages=2), "a.pdf", "eng")
    with pytest.raises(ValueError, match="PDFs can have up to"):
        await extraction.extract(_scan(pages=3), "a.pdf", "eng")
    monkeypatch.setattr(extraction, "MAX_BYTES", 0)
    with pytest.raises(ValueError, match="Documents can be up to"):
        await extraction.extract(_scan(), "a.pdf", "eng")


def test_limits_are_the_same_in_docker_and_in_messages():
    root = Path(__file__).resolve().parents[2]
    size = extraction.MAX_BYTES // 1024**2
    config = (root / "nginx/nginx.conf").read_text()
    assert re.search(rf"\^/api/documents/upload.*{{\s*client_max_body_size {size + 1}M;", config)
    assert re.search(
        rf"location /api/chat/stream {{[^}}]*client_max_body_size {size + 1}M;", config
    )
    kept = temporary.MAX_ATTACHMENTS_BYTES // 1024**2
    assert re.search(
        rf"= /api/chat/temporary/stream/multipart {{\s*client_max_body_size {kept + 1}M;", config
    )
    assert extraction.TOO_LARGE == f"Documents can be up to {size} MB"
    assert extraction.TOO_LONG == f"PDFs can have up to {extraction.MAX_PDF_PAGES} pages"


@pytest.mark.skipif(sys.platform != "darwin", reason="the engine of macOS")
def test_macos_reads_french_and_arabic():
    pytest.importorskip("Vision")
    french = "La réunion a lieu chaque lundi à dix heures"
    arabic = "تجتمع اللجنة كل يوم اثنين في الساعة العاشرة"
    with fitz.open() as pdf:
        page = pdf.new_page(width=500, height=200)
        page.insert_htmlbox(fitz.Rect(20, 20, 480, 90), french)
        page.insert_htmlbox(fitz.Rect(20, 100, 480, 180), f'<p dir="rtl">{arabic}</p>')
        both = page.get_pixmap(matrix=fitz.Matrix(3, 3)).tobytes("png")
        page.draw_rect(fitz.Rect(0, 95, 500, 200), color=(1, 1, 1), fill=(1, 1, 1))
        one = page.get_pixmap(matrix=fitz.Matrix(3, 3)).tobytes("png")
    engine = ocr.MacEngine()
    result = engine.recognize(both, "eng+fra+ara")
    assert french in result.text and arabic in result.text
    result = engine.recognize(one, "eng+fra+ara")
    assert (result.text, result.language) == (french, "eng+fra")
    assert result.words[0]["text"] == "La" and result.words[0]["confidence"] >= 60
    assert all(side >= 0 for side in result.words[0]["box"])

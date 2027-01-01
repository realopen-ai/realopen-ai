"""Documents are read in a program of its own, which gives its memory back."""

import asyncio
import io
import os
import time

import pymupdf
import pytest

from app.config import settings
from app.services.documents import extraction, ocr, reader
from app.services.documents.file_check import DAMAGED, UnreadableFile
from app.services.retrieval import rag


@pytest.fixture
def helper(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_READER_PROCESS", True)
    yield
    for entry, timer in reader._idle:
        timer.cancel()
        entry.stop()
    reader._idle.clear()


def pdf(pages=3):
    with pymupdf.open() as document:
        for number in range(1, pages + 1):
            document.new_page().insert_text((72, 72), f"Invoice number {number} of the year 2026")
        return document.tobytes()


def ended(process, seconds=10):
    process.join(seconds)
    return not process.is_alive()


@pytest.mark.asyncio
@pytest.mark.parametrize("from_disk", [True, False])
async def test_the_program_reads_the_same(helper, tmp_path, from_disk):
    source = pdf(12)
    here = await extraction.extract(source, "a.pdf", language="eng")
    if from_disk:
        (tmp_path / "Rapport été.pdf").write_bytes(source)
        source = tmp_path / "Rapport été.pdf"
    seen = []
    there = await reader.extract(
        source, "a.pdf", language="eng", on_pages=lambda *pages: seen.append(pages)
    )
    assert there == here
    assert seen == [(10, 12)]
    process = reader._idle[0][0].process
    assert process.pid != os.getpid()
    # The next document uses it again.
    await reader.extract(pdf(1), "b.pdf", language="eng")
    assert [entry.process for entry, _ in reader._idle] == [process]


@pytest.mark.asyncio
async def test_it_ends_when_nothing_follows(helper, monkeypatch):
    monkeypatch.setattr(reader, "IDLE_SECONDS", 0.1)
    await reader.extract(pdf(1), "a.pdf", language="eng")
    process = reader._idle[0][0].process
    pid = process.pid
    for _ in range(100):
        await asyncio.sleep(0.05)
        if not reader._idle:
            break
    assert not reader._idle
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except OSError:
            return
        await asyncio.sleep(0.05)
    pytest.fail("the program is still there")


@pytest.mark.asyncio
async def test_problems_are_told_as_before(helper, tmp_path):
    with pytest.raises(UnreadableFile, match="damaged") as found:
        await reader.extract(b"%PDF-1.4 nothing", "a.pdf", language="eng")
    assert str(found.value) == DAMAGED
    (tmp_path / "empty.pdf").touch()
    with pytest.raises(UnreadableFile, match="empty"):
        await reader.extract(tmp_path / "empty.pdf", "empty.pdf", language="eng")
    assert len(reader._idle) == 1  # the same program goes on


@pytest.mark.asyncio
async def test_a_program_that_ended_is_replaced(helper):
    await reader.extract(pdf(1), "a.pdf", language="eng")
    reader._idle[0][0].process.kill()
    assert ended(reader._idle[0][0].process)
    result, _ = await reader.extract(pdf(2), "a.pdf", language="eng")
    assert len(result.pages) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["cancelled", "deleted"])
async def test_a_reading_can_be_stopped(helper, tmp_path, how):
    file = tmp_path / "long.pdf"
    file.write_bytes(pdf(1500))
    started = asyncio.Event()
    task = asyncio.create_task(
        reader.extract(file, "long.pdf", language="eng", on_pages=lambda *_: started.set())
    )
    await asyncio.wait_for(started.wait(), 30)
    (working,) = reader._working
    begin = time.monotonic()
    if how == "cancelled":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await asyncio.to_thread(reader.stop_reading, tmp_path)
        with pytest.raises(reader.ReaderStopped):
            await task
    assert time.monotonic() - begin < 5
    assert not reader._working and not reader._idle
    file.unlink()


@pytest.mark.asyncio
async def test_plain_text_needs_no_program(helper):
    result, _ = await reader.extract(b"Hello", "a.txt")
    assert result.pages[0].text == "Hello" and not reader._idle


@pytest.mark.asyncio
async def test_pictures_are_read_there_on_a_mac(helper, monkeypatch):
    asked = []

    async def recognize(image, language):
        asked.append(language)
        return ocr.OCRResult("Words", "macos", language, [])

    monkeypatch.setattr(reader, "recognize", recognize)
    monkeypatch.setattr(ocr, "default_engine", ocr.MacEngine())
    assert (await ocr.recognize(b"picture", "fra")).text == "Words" and asked == ["fra"]


@pytest.mark.asyncio
async def test_an_upload_is_written_to_disk_and_moved(tmp_path, monkeypatch):
    monkeypatch.setattr(rag, "get_documents_root", lambda: tmp_path)
    monkeypatch.setattr(rag, "get_document_dir", lambda ident: tmp_path / str(ident))

    class Upload:
        file = io.BytesIO(b"content")

    path = await rag.receive_upload(Upload)
    assert path.read_bytes() == b"content" and path.name.startswith(rag.UPLOADING)
    saved = await rag.save_uploaded_file(path, "a.pdf", "ident")
    assert saved.endswith("/ident/a.pdf") and not path.exists()
    assert (tmp_path / "ident" / "a.pdf").read_bytes() == b"content"

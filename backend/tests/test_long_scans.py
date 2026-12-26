"""A long scan is searchable with the text it came with, then read again."""

import asyncio
import uuid
from types import SimpleNamespace

import fitz
import pytest
from sqlalchemy.sql import Delete, Update

from app.services.documents import extraction, ocr
from app.services.retrieval import rag
from tests.test_scanned_pages import PARAGRAPH, _reads, _scan


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    engine = SimpleNamespace(rereads_scans=True, languages=lambda: {"eng"})
    monkeypatch.setattr(ocr, "default_engine", engine)
    monkeypatch.setattr(extraction, "DRAFT_PAGES", 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(("pages", "draft"), [(2, False), (3, True)])
async def test_only_a_long_scan_is_read_in_two_steps(monkeypatch, pages, draft):
    calls = _reads(monkeypatch, PARAGRAPH * 8)
    result, snapshot = await extraction.extract(_scan(pages=pages), "a.pdf", "eng", draft=True)
    assert snapshot["draft"] is draft
    assert len(calls) == (0 if draft else pages)
    assert result.pages[0].text.startswith("Tbe montb1y" if draft else PARAGRAPH[:10])

    _, snapshot = await extraction.extract(_scan(pages=pages), "a.pdf", "eng")
    assert snapshot["draft"] is False and len(calls) == (0 if draft else pages) + pages


class _Store:
    """One document row, and the passages saved for it."""

    def __init__(self):
        self.error, self.status, self.rows, self.document = None, "digesting", [], None

    def session(self):
        return _Session(self)


class _Session:
    def __init__(self, store):
        self.store, self.new, self.values, self.cleared = store, [], None, None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def add(self, row):
        self.store.document = row

    def add_all(self, rows):
        self.new += rows

    async def refresh(self, row):
        pass

    async def rollback(self):
        pass

    async def commit(self):
        if self.cleared == "text":
            self.store.rows = [row for row in self.store.rows if row.chunk_type != "text"]
        elif self.cleared:
            self.store.rows = []
        self.store.rows = self.store.rows + self.new
        self.new, self.cleared = [], None
        if self.values:
            self.store.error = self.values.get("digestion_error", self.store.error)
            self.store.status = self.values.get("digestion_status", self.store.status)

    async def execute(self, statement):
        if isinstance(statement, Delete):
            self.cleared = "text" if "chunk_type" in str(statement) else "all"
        elif isinstance(statement, Update):
            conditions = statement.compile().params
            guarded = "digestion_error_1" in conditions
            if not guarded or self.store.error == conditions["digestion_error_1"]:
                self.values = {k: v for k, v in conditions.items() if not k.endswith("_1")}
        asked = str(statement)
        found = self.store.document
        if asked.startswith("SELECT documents.digestion_error"):
            found = self.store.error
        elif "content_hash =" in asked:
            found = None
        return SimpleNamespace(
            one=lambda: (len(self.store.rows), 0),
            first=lambda: ("documents/x/a.pdf",),
            scalar_one_or_none=lambda: found,
            all=lambda: [(row.image_path, row.text) for row in self.store.rows if row.image_path],
        )


@pytest.fixture
def library(monkeypatch, tmp_path):
    store = _Store()
    data = _scan(pages=3)
    (tmp_path / "a.pdf").write_bytes(data)

    async def embed(texts):
        return [[0.1] * 768 for _ in texts]

    async def saved(*args):
        return "documents/x/a.pdf"

    async def get(db, doc_id):
        store.document.digestion_error = store.error
        store.document.file_path = "documents/x/a.pdf"
        return store.document

    monkeypatch.setattr(rag, "get_embeddings", embed)
    monkeypatch.setattr(rag, "save_uploaded_file", saved)
    monkeypatch.setattr(rag, "get_document", get)
    monkeypatch.setattr(rag, "get_document_dir", lambda doc_id: tmp_path)
    monkeypatch.setattr(rag, "resolve_document_path", lambda path: tmp_path / "a.pdf")
    monkeypatch.setattr(rag, "async_session_factory", store.session)
    monkeypatch.setattr(rag, "_one_at_a_time", asyncio.Lock())

    async def add():
        await rag.digest_document(
            store.session(), file_bytes=data, filename="a.pdf", scope="public"
        )
        return list(rag._improving)

    store.add_file = add
    return store


@pytest.mark.asyncio
async def test_a_long_scan_is_searchable_first_and_better_later(monkeypatch, library):
    _reads(monkeypatch, PARAGRAPH * 8)
    tasks = await library.add_file()
    assert (library.status, library.error) == ("ready", rag.IMPROVING)
    assert library.rows and all("Tbe montb1y" in row.text for row in library.rows)

    await asyncio.gather(*tasks)
    assert (library.status, library.error) == ("ready", None)
    assert library.rows and not any("Tbe montb1y" in row.text for row in library.rows)


@pytest.mark.asyncio
async def test_a_failure_keeps_the_first_text(monkeypatch, library):
    _reads(monkeypatch, PARAGRAPH * 8)
    tasks = await library.add_file()
    before = library.rows

    async def fail(*args, **options):
        raise RuntimeError("no memory")

    monkeypatch.setattr(extraction, "extract", fail)
    await asyncio.gather(*tasks)
    assert (library.status, library.error) == ("ready", None)
    assert library.rows == before


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_a_document_changed_meanwhile_is_left_alone(monkeypatch, library, fails):
    tasks = await library.add_file()

    async def recognize(image, language="eng", *, engine=None):
        # The user takes the document out of the index while it is read.
        library.status, library.error, library.rows = "not_indexed", None, []
        return ocr.OCRResult(PARAGRAPH * 8, "fake", language)

    async def broken(texts):
        raise RuntimeError("no model")

    monkeypatch.setattr(ocr, "recognize", recognize)
    if fails:
        monkeypatch.setattr(rag, "get_embeddings", broken)
    await asyncio.gather(*tasks)
    assert (library.status, library.error, library.rows) == ("not_indexed", None, [])


@pytest.mark.asyncio
async def test_reading_goes_on_after_a_restart(monkeypatch):
    waiting, started = [uuid.uuid4(), uuid.uuid4()], []

    class Session(_Session):
        async def scalars(self, statement):
            assert rag.IMPROVING in statement.compile().params.values()
            return SimpleNamespace(all=lambda: waiting)

    monkeypatch.setattr(rag, "async_session_factory", lambda: Session(_Store()))
    monkeypatch.setattr(rag, "improve_in_background", started.append)
    await rag.resume_improvements()
    assert started == waiting


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "later"), [(0, True), (2, False)])
async def test_many_pictures_are_described_after_the_text(
    monkeypatch, library, tmp_path, limit, later
):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "The rent is 950 euros. " * 3)
        for number in range(2):
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80 + number))
            image.clear_with(90)
            image.set_rect(fitz.IRect(20, 20, 60, 60), (250, 250, 250))
            page.insert_image(fitz.Rect(50, 100, 130, 180) + (90 * number, 0) * 2, pixmap=image)
        data = pdf.tobytes()
    (tmp_path / "a.pdf").write_bytes(data)

    async def describe(image):
        return "A drawing of a house"

    async def save(*args):
        return "images/1.png"

    async def nothing(*args):
        return ""

    monkeypatch.setattr(rag, "PICTURES_AT_ONCE", limit)
    monkeypatch.setattr(rag, "describe_image_with_vision", describe)
    monkeypatch.setattr(rag, "save_image_file_async", save)
    monkeypatch.setattr(rag, "text_in_picture", nothing)

    def pictures():
        return sum(row.chunk_type == "image_description" for row in library.rows)

    await rag.digest_document(library.session(), file_bytes=data, filename="a.pdf", scope="public")
    assert library.error == (rag.IMPROVING if later else None)
    assert pictures() == (0 if later else 2) and len(library.rows) > 0
    await asyncio.gather(*rag._improving)
    assert library.error is None and pictures() == 2


@pytest.mark.asyncio
async def test_the_pages_read_are_reported(library):
    with fitz.open() as pdf:
        for _ in range(25):
            pdf.new_page().insert_text((50, 50), "The rent is 950 euros. " * 3)
        data = pdf.tobytes()
    seen = []
    await rag.digest_document(
        library.session(),
        file_bytes=data,
        filename="a.pdf",
        scope="public",
        progress=lambda step: seen.append(step.details),
    )
    assert [text for text in seen if text.startswith("Reading page")] == [
        "Reading page 10/25",
        "Reading page 20/25",
    ]


@pytest.mark.asyncio
async def test_the_passages_embedded_are_reported(monkeypatch, library):
    monkeypatch.setattr(rag, "EMBEDDED_AT_ONCE", 2)
    with fitz.open() as pdf:
        for number in range(5):
            pdf.new_page().insert_text((50, 50), f"The rent of house {number} is 950 euros. " * 2)
        data = pdf.tobytes()
    seen = []
    await rag.digest_document(
        library.session(), file_bytes=data, filename="a.pdf", scope="public", progress=seen.append
    )
    steps = [(step.percent, step.details) for step in seen if step.stage == "embedding"]
    assert steps[1:] == [(81, "Embedding 2/5"), (87, "Embedding 4/5")]
    assert len(library.rows) == 5


@pytest.mark.asyncio
async def test_the_better_text_does_not_wait_for_the_pictures(monkeypatch, library, tmp_path):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "The rent is 950 euros. " * 3)
        for number in range(2):
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80 + number))
            image.clear_with(90)
            image.set_rect(fitz.IRect(20, 20, 60, 60), (250, 250, 250))
            page.insert_image(fitz.Rect(50, 100, 130, 180) + (90 * number, 0) * 2, pixmap=image)
        data = pdf.tobytes()
    (tmp_path / "a.pdf").write_bytes(data)
    monkeypatch.setattr(rag, "PICTURES_AT_ONCE", 0)
    saved = []

    async def describe(image):
        saved.append([id(row) for row in library.rows])
        return "A drawing"

    async def save(*args):
        return "images/1.png"

    async def nothing(*args):
        return ""

    monkeypatch.setattr(rag, "describe_image_with_vision", describe)
    monkeypatch.setattr(rag, "save_image_file_async", save)
    monkeypatch.setattr(rag, "text_in_picture", nothing)
    await rag.digest_document(library.session(), file_bytes=data, filename="a.pdf", scope="public")
    first = [id(row) for row in library.rows]
    await asyncio.gather(*rag._improving)
    assert len(saved) == 2 and saved[0] and saved[0] != first
    assert [row.chunk_index for row in library.rows] == list(range(len(library.rows)))


def _with_pictures(shades):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "The rent is 950 euros. " * 3)
        for number, shade in enumerate(shades):
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 80))
            image.clear_with(shade)
            image.set_rect(fitz.IRect(20, 20, 60, 60), (250, 250, 250))
            page.insert_image(fitz.Rect(50, 100, 130, 180) + (90 * number, 0) * 2, pixmap=image)
        return pdf.tobytes()


@pytest.mark.asyncio
@pytest.mark.parametrize("model_runs", [True, False])
async def test_old_picture_descriptions_stay_until_there_are_new_ones(
    monkeypatch, library, tmp_path, model_runs
):
    async def describe(image):
        seen.append([row.text for row in library.rows if row.image_path])
        return f"Drawing, {word}" if word else ""

    async def nothing(*args):
        return ""

    monkeypatch.setattr(rag, "PICTURES_AT_ONCE", 1)
    monkeypatch.setattr(rag, "describe_image_with_vision", describe)
    monkeypatch.setattr(rag, "text_in_picture", nothing)
    monkeypatch.setattr(rag, "resolve_document_path", lambda path: tmp_path / path.split("/")[-1])
    data, seen, word = _with_pictures([90, 160]), [], "first"
    (tmp_path / "a.pdf").write_bytes(data)
    await rag.digest_document(library.session(), file_bytes=data, filename="a.pdf", scope="public")
    await asyncio.gather(*rag._improving)
    files = sorted(path.name for path in tmp_path.glob("image_*"))
    assert len(files) == 2

    # One picture is another one now, as after a better reading of the page.
    data, seen, word = _with_pictures([90, 200]), [], "second" if model_runs else ""
    library.error = rag.IMPROVING
    await rag.digest_document(
        library.session(),
        file_bytes=data,
        filename="a.pdf",
        scope="public",
        reuse_doc_id=library.document.id,
        improving=True,
    )
    assert all(sum("Drawing, first" in text for text in texts) == 2 for texts in seen)
    texts = [row.text for row in library.rows if row.image_path]
    if model_runs:
        assert all("Drawing, second" in text for text in texts)
    else:
        assert ["Drawing, first" in text for text in texts] == [True, False]
    # The picture that is gone from the document is gone from the disk.
    assert len(list(tmp_path.glob("image_*"))) == 2
    assert sorted(path.name for path in tmp_path.glob("image_*")) != files
    assert (tmp_path / "a.pdf").exists()


@pytest.mark.asyncio
async def test_a_damaged_pdf_is_called_damaged():
    from app.services.documents.file_check import DAMAGED, UnreadableFile

    with pytest.raises(UnreadableFile, match=DAMAGED):
        await extraction.extract(b"not a pdf at all", "book.pdf")

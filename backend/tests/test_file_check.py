"""Files that cannot be read are explained instead of failing with a library message."""

import io
import zipfile
import zlib
from types import SimpleNamespace

import docx
import openpyxl
import pptx
import pymupdf
import pytest
from fastapi import HTTPException, UploadFile

from app.services.chat.temporary import TemporaryChat
from app.services.documents import libreoffice
from app.services.documents.extraction import extract
from app.services.documents.file_check import (
    DAMAGED,
    EMPTY,
    LOCKED,
    NEEDS_LIBREOFFICE,
    OLD_FORMAT,
    READ_AS,
    UNPACKS_TOO_LARGE,
    UnreadableFile,
    check_file,
)
from app.services.documents.formats import ExtractedPage, extract_content_async
from app.services.retrieval.rag import _has_text

OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600


def _pdf(**options) -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 60), "Enough words on this page to be read")
        return document.tobytes(**options)


def _zip() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("a.txt", "x")
    return out.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [extract, extract_content_async])
@pytest.mark.parametrize(
    "name,data,message",
    [
        ("a.pdf", b"", EMPTY),
        ("a.txt", b"", EMPTY),
        ("a.docx", OLD_OFFICE + "EncryptedPackage".encode("utf-16-le"), LOCKED),
        ("a.xlsx", OLD_OFFICE, DAMAGED),
        ("a.docx", _zip(), DAMAGED),
        ("a.pptx", b"PK\x03\x04 cut", DAMAGED),
        ("a.pdf", b"hello", DAMAGED),
        (
            "A.PDF",
            _pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o"),
            LOCKED,
        ),
    ],
)
async def test_unreadable_files_are_explained(read, name, data, message):
    with pytest.raises(UnreadableFile) as error:
        await read(data, name)
    assert str(error.value) == message


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["a.doc", "a.xls", "a.ppt"])
@pytest.mark.parametrize("installed,message", [(False, OLD_FORMAT), (True, DAMAGED)])
async def test_old_office_files_are_never_read_as_text(
    monkeypatch, name, installed, message
):
    async def not_converted(*args):
        return None

    monkeypatch.setattr(libreoffice, "is_available", lambda: installed)
    monkeypatch.setattr(libreoffice, "convert_legacy_document", not_converted)
    with pytest.raises(UnreadableFile) as error:
        await extract_content_async(OLD_OFFICE, name)
    assert str(error.value) == message


@pytest.mark.asyncio
async def test_text_with_an_old_office_name_is_still_read(monkeypatch):
    monkeypatch.setattr(libreoffice, "is_available", lambda: False)
    result = await extract_content_async(b"Some words", "a.doc")
    assert result.pages[0].text == "Some words"


@pytest.mark.asyncio
async def test_a_pdf_that_only_limits_printing_is_read():
    data = _pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o")
    result = await extract_content_async(data, "a.pdf")
    assert result.pages[0].text == "Enough words on this page to be read"


@pytest.mark.asyncio
async def test_a_temporary_chat_names_the_file_at_fault():
    chat = SimpleNamespace(attachments=[])
    files = [
        (UploadFile(io.BytesIO(b"Some words"), filename="good.txt"), False),
        (UploadFile(io.BytesIO(b""), filename="empty.txt"), False),
    ]
    with pytest.raises(HTTPException) as error:
        await TemporaryChat.attach(chat, files, 0)
    assert (error.value.status_code, error.value.detail) == (422, EMPTY)
    assert error.value.filename == "empty.txt"
    assert chat.attachments == []


def _retyped(data: bytes, old: str, new: str) -> bytes:
    """The same Office file with the content type of one that holds macros."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "[Content_Types].xml":
                assert old.encode() in content
                content = content.replace(old.encode(), new.encode())
            target.writestr(name, content)
    return out.getvalue()


def _with_macros(kind: str) -> bytes:
    office = "application/vnd.openxmlformats-officedocument."
    out = io.BytesIO()
    if kind == "docm":
        document = docx.Document()
        document.add_paragraph("Rain falls")
        document.save(out)
        types = f"{office}wordprocessingml.document", "application/vnd.ms-word.document"
    elif kind == "xlsm":
        workbook = openpyxl.Workbook()
        workbook.active.title = "Weather"
        workbook.active["A1"] = "Rain falls"
        workbook.save(out)
        types = f"{office}spreadsheetml.sheet", "application/vnd.ms-excel.sheet"
    else:
        deck = pptx.Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Rain falls"
        deck.save(out)
        types = (
            f"{office}presentationml.presentation",
            "application/vnd.ms-powerpoint.presentation",
        )
    return _retyped(out.getvalue(), f"{types[0]}.main+xml", f"{types[1]}.macroEnabled.main+xml")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "place"),
    [("docm", {}), ("xlsm", {"sheet": "Weather"}), ("pptm", {"slide": 1})],
)
async def test_files_with_macros_are_read_without_libreoffice(monkeypatch, kind, place):
    monkeypatch.setattr(libreoffice, "is_available", lambda: False)
    _, snapshot = await extract(_with_macros(kind), f"a.{kind}")
    section = snapshot["sections"][0]
    assert "Rain falls" in section["title"] + section["content"]
    assert place.items() <= section.items()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "data"),
    [("a.odt", _zip()), ("a.ods", _zip()), ("a.odp", b"x"), ("a.rtf", b"{\\rtf1 Rain}")],
)
@pytest.mark.parametrize("installed,message", [(False, NEEDS_LIBREOFFICE), (True, DAMAGED)])
async def test_open_documents_are_never_read_as_text(monkeypatch, name, data, installed, message):
    async def not_converted(*args):
        return None

    monkeypatch.setattr(libreoffice, "is_available", lambda: installed)
    monkeypatch.setattr(libreoffice, "convert_legacy_document", not_converted)
    with pytest.raises(UnreadableFile) as error:
        await extract_content_async(data, name)
    assert str(error.value) == message


@pytest.mark.asyncio
async def test_a_locked_open_document_is_explained():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("META-INF/manifest.xml", "<manifest:encryption-data/>")
    with pytest.raises(UnreadableFile) as error:
        await extract_content_async(out.getvalue(), "a.odt")
    assert str(error.value) == LOCKED


def test_every_document_type_of_the_app_is_accepted_and_shown():
    from app.api.documents import _ALLOWED_EXTENSIONS
    from app.services.documents.preview_cache import DOCUMENT_PREVIEW_FORMATS

    assert set(READ_AS) <= _ALLOWED_EXTENSIONS == DOCUMENT_PREVIEW_FORMATS


def _with_large_part(source: bytes, name: str, piece: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as old:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
            for part in old.namelist():
                new.writestr(part, old.read(part))
            new.writestr(name, piece * (60 * 1024**2 // len(piece)))
    return out.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [extract, extract_content_async])
@pytest.mark.parametrize("extension", ["docx", "xlsx", "pptx", "docm", "odt"])
async def test_a_small_file_made_to_fill_the_memory_is_not_opened(read, extension):
    data = _with_large_part(_zip(), "word/document.xml", b"<w:p/>")
    assert len(data) < 500_000
    with pytest.raises(UnreadableFile) as error:
        await read(data, f"report.{extension}")
    assert str(error.value) == UNPACKS_TOO_LARGE


def test_a_large_blank_picture_or_an_ordinary_table_is_no_reason_to_refuse():
    check_file(_with_large_part(_zip(), "word/media/image1.bmp", b"\xff"), "report.docx")
    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet()
    for _ in range(40_000):
        sheet.append([0] * 50)
    out = io.BytesIO()
    book.save(out)
    with zipfile.ZipFile(out) as archive:
        part = archive.getinfo("xl/worksheets/sheet1.xml")
    assert part.file_size > 50 * 1024**2  # otherwise this proves nothing
    check_file(out.getvalue(), "table.xlsx")


def _pdf_with(content: bytes, about: bytes = b"") -> bytes:
    packed = zlib.compress(content, 9)
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 60), "Enough words on this page to be read")
        data = document.tobytes()
    part = b"900 0 obj\n<<%s/Length %d/Filter/FlateDecode>>\nstream\n%s\nendstream\nendobj\n"
    return data + part % (about, len(packed), packed)


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [extract, extract_content_async])
async def test_a_small_pdf_made_to_fill_the_memory_is_not_opened(read):
    """A PDF of 90 KB took more than 3 GB."""
    data = _pdf_with(b"(a) Tj " * 2_000_000)
    assert len(data) < 100_000
    with pytest.raises(UnreadableFile) as error:
        await read(data, "report.pdf")
    assert str(error.value) == UNPACKS_TOO_LARGE


def test_a_large_drawing_or_a_blank_scan_is_no_reason_to_refuse_a_pdf():
    drawing = b"".join(b"%d %d m %d 9 l S\n" % (n, n * 7 % 613, n % 89) for n in range(700_000))
    assert len(drawing) > 10 * 1024**2  # otherwise this proves nothing
    check_file(_pdf_with(drawing), "map.pdf")
    check_file(_pdf_with(b"\xff" * 20_000_000, b"/Type/XObject /Subtype /Image"), "scan.pdf")


@pytest.mark.parametrize("name", ["a.txt", "a.csv", "A.MD"])
@pytest.mark.parametrize(
    "data", [_pdf(), _zip(), OLD_OFFICE, b"\x89PNG\r\n\x1a\n....", b"\xff\xd8\xff\xe0...."]
)
def test_a_renamed_file_is_not_read_as_text(name, data):
    with pytest.raises(UnreadableFile, match=DAMAGED):
        check_file(data, name)


@pytest.mark.parametrize("text", ["PK is a short word", "é, à", "A,B\n1,2"])
@pytest.mark.parametrize("encoding", ["utf-8", "latin-1", "utf-16"])
def test_text_in_any_encoding_is_accepted(text, encoding):
    check_file(text.encode(encoding), "a.txt")


@pytest.mark.parametrize(
    "texts,found",
    [
        ([], False),
        (["", "  \n\n "], False),
        (["# Sheet: Sheet1", "# Sheet: Sheet2\n"], False),
        (["", "Page two has words"], True),
        (["# Sheet: Sheet1\nRent,950"], True),
    ],
)
def test_blank_documents_are_noticed(texts, found):
    pages = [ExtractedPage(page_number=n, text=text) for n, text in enumerate(texts, 1)]
    assert _has_text(pages) is found

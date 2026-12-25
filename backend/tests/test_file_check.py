"""Files that cannot be read are explained instead of failing with a library message."""

import io
import zipfile
from types import SimpleNamespace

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
    OLD_FORMAT,
    UnreadableFile,
)
from app.services.retrieval.rag import extract_content_async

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

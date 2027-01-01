"""Say clearly why an uploaded file cannot be read."""

from __future__ import annotations

import mmap
import re
import zipfile
import zlib
from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

EMPTY = "This file is empty."
LOCKED = "This file is protected by a password. Remove the password, then add it again."
DAMAGED = "This file is damaged or has the wrong type. Save a new copy, then add it again."
UNPACKS_TOO_LARGE = "This file unpacks to an unusually large size, so it was not opened. Save a new copy, then add it again."
NO_TEXT = "No text was found in this file, so there is nothing to search. Check that its pages are not blank."
IMAGE = "This image could not be read. Choose a valid image file."
OLD_FORMAT = "This is an old Office format. Save it as docx, xlsx or pptx, or install LibreOffice in Settings, then add it again."
NEEDS_LIBREOFFICE = "This type of file needs LibreOffice. Install it in Settings, or save the file as docx, xlsx or pptx, then add it again."

# Files that are read like one of the current Office formats.
READ_AS = {
    "doc": "docx",
    "docm": "docx",
    "odt": "docx",
    "rtf": "docx",
    "xls": "xlsx",
    "xlsm": "xlsx",
    "ods": "xlsx",
    "ppt": "pptx",
    "pptm": "pptx",
    "odp": "pptx",
}
OPEN_DOCUMENT = {"odt", "ods", "odp"}

# Office files with a password are stored in the container of the old formats.
OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENCRYPTED = "EncryptedPackage".encode("utf-16-le")

# Read as text, a renamed PDF, Office file or picture would be saved as gibberish.
PLAIN_TEXT = {"txt", "md", "markdown", "csv", "tsv"}
_NOT_TEXT = (b"%PDF-", b"PK\x03\x04", b"\x89PNG\r\n", b"\xff\xd8\xff", b"GIF89a", OLD_OFFICE)

# A large table packs 16 times, or 29 with the same sentence in every cell.
_LARGE_PART = 50 * 1024**2
_USUAL_PACKING = 100
# PDFium takes about 40 times the size of a page's text.
_LARGE_PDF_TEXT = 10 * 1024**2
_PDF_PICTURE = re.compile(rb"/Subtype\s*/Image\b")
_PDF_STREAM = re.compile(rb"(?<!end)stream\r?\n")


class UnreadableFile(ValueError):
    """A file that cannot be read; the message is written for the user."""


def check_image(buf: bytes) -> None:
    """Raise UnreadableFile for an image that no vision model could open."""
    try:
        with Image.open(BytesIO(buf)):
            pass
    except UnidentifiedImageError as error:
        raise UnreadableFile(IMAGE) from error
    except (OSError, ValueError, Image.DecompressionBombError):
        return  # a known format: the model decides


def _is_locked_open_document(buf: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(buf)) as archive:
            with archive.open("META-INF/manifest.xml") as manifest:
                return b"encryption-data" in manifest.read(5_000_000)
    except Exception:
        return False  # damaged files are explained when they are read


def _unpacks_too_large(buf: bytes) -> bool:
    """Tell a small file made to fill the memory: 200 KB of Word can take gigabytes.

    The sizes named in the file can be trusted: nothing is unpacked beyond them.
    """
    try:
        with zipfile.ZipFile(BytesIO(buf)) as archive:
            return any(
                part.file_size > max(_LARGE_PART, _USUAL_PACKING * part.compress_size)
                for part in archive.infolist()
                if part.filename.lower().endswith((".xml", ".rels"))
            )
    except Exception:
        return False  # damaged files are explained when they are read


def pdf_unpacks_too_large(buf: bytes) -> bool:
    """The same for a PDF: its packed parts are measured without keeping them.

    Pictures are left out. A blank scan packs very well, and is read by its size.
    """
    total = 0
    for found in _PDF_STREAM.finditer(buf):
        about = buf[max(0, found.start() - 1000) : found.start()].rpartition(b"obj")[2]
        if _PDF_PICTURE.search(about):
            continue
        stream, position, size = zlib.decompressobj(), found.end(), 0
        try:
            while not stream.eof and total + size <= _LARGE_PDF_TEXT:
                piece = stream.unconsumed_tail
                if not piece:
                    piece = buf[position : position + 65536]
                    position += len(piece)
                    if not piece:
                        break
                size += len(stream.decompress(piece, 1024**2))
        except zlib.error:
            pass  # not packed, or packed in another way
        rest = len(stream.unconsumed_tail) + len(stream.unused_data)
        if size > _USUAL_PACKING * (position - found.end() - rest):
            total += size
            if total > _LARGE_PDF_TEXT:
                return True
    return False


def check_file(source: bytes | Path, filename: str) -> None:
    """Raise UnreadableFile for empty and locked files, before reading them."""
    if not isinstance(source, Path):
        return _check(source, source, filename)
    if not source.stat().st_size:
        raise UnreadableFile(EMPTY)
    with open(source, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        _check(buf, source, filename)


def _check(buf: bytes | mmap.mmap, source: bytes | Path, filename: str) -> None:
    if not buf:
        raise UnreadableFile(EMPTY)
    extension = filename.lower().rpartition(".")[2]
    if extension in PLAIN_TEXT and buf.startswith(_NOT_TEXT):
        raise UnreadableFile(DAMAGED)
    if extension in {"docx", "xlsx", "pptx", "docm", "xlsm", "pptm"} and buf.startswith(OLD_OFFICE):
        raise UnreadableFile(LOCKED if _ENCRYPTED in buf else DAMAGED)
    if extension in OPEN_DOCUMENT and _is_locked_open_document(buf):
        raise UnreadableFile(LOCKED)
    if extension in {"docx", "xlsx", "pptx", *READ_AS} and _unpacks_too_large(buf):
        raise UnreadableFile(UNPACKS_TOO_LARGE)
    if extension == "pdf":
        from app.services.documents.pdfium import is_locked, open_pdf

        if pdf_unpacks_too_large(buf):
            raise UnreadableFile(UNPACKS_TOO_LARGE)
        try:
            with open_pdf(source):
                pass
        except Exception as error:
            # Another reader may still open one that is only damaged.
            if is_locked(error):
                raise UnreadableFile(LOCKED) from error

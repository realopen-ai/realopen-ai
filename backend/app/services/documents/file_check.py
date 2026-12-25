"""Say clearly why an uploaded file cannot be read."""

from __future__ import annotations

import zipfile
from io import BytesIO

from PIL import Image, UnidentifiedImageError

EMPTY = "This file is empty."
LOCKED = "This file is protected by a password. Remove the password, then add it again."
DAMAGED = "This file is damaged or has the wrong type. Save a new copy, then add it again."
UNPACKS_TOO_LARGE = "This file unpacks to an unusually large size, so it was not opened. Save a new copy, then add it again."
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

# A large table packs 16 times, or 29 with the same sentence in every cell.
_LARGE_PART = 50 * 1024**2
_USUAL_PACKING = 100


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


def check_file(buf: bytes, filename: str) -> None:
    """Raise UnreadableFile for empty and locked files, before reading them."""
    if not buf:
        raise UnreadableFile(EMPTY)
    extension = filename.lower().rpartition(".")[2]
    if extension in {"docx", "xlsx", "pptx", "docm", "xlsm", "pptm"} and buf.startswith(OLD_OFFICE):
        raise UnreadableFile(LOCKED if _ENCRYPTED in buf else DAMAGED)
    if extension in OPEN_DOCUMENT and _is_locked_open_document(buf):
        raise UnreadableFile(LOCKED)
    if extension in {"docx", "xlsx", "pptx", *READ_AS} and _unpacks_too_large(buf):
        raise UnreadableFile(UNPACKS_TOO_LARGE)
    if extension == "pdf":
        import pymupdf

        try:
            with pymupdf.open(stream=buf, filetype="pdf") as document:
                locked = bool(document.needs_pass)
        except Exception:
            return  # another reader may still open it
        if locked:
            raise UnreadableFile(LOCKED)

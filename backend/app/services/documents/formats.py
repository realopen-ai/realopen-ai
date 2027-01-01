"""Read the text and pictures of each kind of document.

Kept apart from search and the database, so that the program that reads
documents (reader.py) starts quickly and with little memory.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from app.services.documents.file_check import (
    DAMAGED,
    NEEDS_LIBREOFFICE,
    OLD_FORMAT,
    OLD_OFFICE,
    OPEN_DOCUMENT,
    READ_AS,
    UnreadableFile,
    check_file,
)
from app.services.documents.file_text import (
    decode_text,
    slide_text,
    word_text,
    workbook_pages,
)
from app.services.documents.pdf_images import pdf_pictures
from app.services.documents.pdf_text import pdf_pages


def _log(msg: str, *args: Any) -> None:
    """Always-visible print() logger.

    Uses print() with flush=True so output appears immediately in the
    container logs — no DEBUG flag needed. This is critical for
    debugging digestion hangs in production where logger.debug output
    is suppressed by uvicorn's default config.
    """
    try:
        formatted = msg % args if args else msg
    except (TypeError, ValueError):
        formatted = f"{msg} {args}"
    print(f"[rag] {formatted}", flush=True)


# ---------------------------------------------------------------------------
# Text sanitization — PostgreSQL rejects 0x00 in TEXT/VARCHAR columns
# ---------------------------------------------------------------------------


# Match any character that PostgreSQL TEXT cannot store. PostgreSQL's
# TEXT type rejects:
#   - 0x00 (NUL byte) — ALWAYS rejected, causes
#     `invalid byte sequence for encoding "UTF8": 0x00`
#   - Lone surrogates (U+D800..U+DFFF) — can't be encoded to UTF-8 by
#     asyncpg, cause `UnicodeEncodeError` on the wire
# PDF extractors (pdfplumber, pypdf) occasionally emit NUL bytes for
# broken/garbled text streams; python-docx and openpyxl can too if the
# source file has weird encoding. We strip these aggressively at every
# text-entry point so a single bad page can't poison the whole INSERT.
_SURROGATE_RE = re.compile("[\ud800-\udfff]")  # lone surrogate range


def _sanitize_text_for_pg(s: Any) -> str:
    """Strip characters that PostgreSQL TEXT/VARCHAR cannot store.

    This is the defensive fix for the production crash:
        `asyncpg.exceptions.CharacterNotInRepertoireError: invalid byte
        sequence for encoding "UTF8": 0x00`

    PDF/DOCX/XLSX extractors can occasionally produce NUL bytes (0x00)
    from garbled text streams, and asyncpg rejects the entire INSERT
    batch when any single parameter contains one — taking down the whole
    digestion and leaving the SQLAlchemy session in a poisoned
    "rolled-back" state where even the failure handler can't update the
    doc row.

    We strip:
      - "\\x00" NUL bytes (the actual production crash)
      - Lone UTF-16 surrogates (U+D800..U+DFFF) — can't be UTF-8 encoded
      - Other C0/C1 control chars are KEPT (newlines, tabs are valid)

    Also coerces None → "" so callers can use it on Optional[str].
    """
    if s is None:
        return ""
    if not isinstance(s, str):
        try:
            s = str(s)
        except Exception:
            return ""
    # Remove NUL bytes (the actual crash) — done first, separately, so
    # it's obvious in the code what we're defending against.
    if "\x00" in s:
        s = s.replace("\x00", "")
    # Remove lone surrogates that can't be UTF-8 encoded.
    if _SURROGATE_RE.search(s):
        s = _SURROGATE_RE.sub("\ufffd", s)  # replacement char
    return s


@dataclass
class ExtractedPage:
    """One page of extracted text from a document.

    For non-paginated formats (TXT/MD/CSV), the entire text is one "page"
    with page_number=1 so the chunker and citation logic don't have to
    special-case them.
    """

    page_number: int
    text: str


@dataclass
class ExtractedImage:
    """An image extracted from a document, with the page it appeared on."""

    page_number: int
    image_bytes: bytes
    # Original format hint ("PNG", "JPEG", etc.) — used to pick a filename
    # extension when persisting to disk.
    format_hint: str = "PNG"
    fills_page: bool = False  # a scan or a background, only known for PDFs


@dataclass
class ExtractionResult:
    """Output of the text + image extraction stage."""

    pages: List[ExtractedPage] = field(default_factory=list)
    images: List[ExtractedImage] = field(default_factory=list)
    mime_type: str = "text/plain"


def get_file_extension(filename: str) -> str:
    """Lowercase extension without the dot, e.g. 'pdf'."""
    return Path(filename).suffix.lower().lstrip(".")


# ---------------------------------------------------------------------------
# Text + image extraction — per-format extractors
# ---------------------------------------------------------------------------


def _extract_txt(buf: bytes) -> ExtractionResult:
    """Plain text — entire content becomes one page."""
    text = decode_text(buf)
    # Sanitize: strip NUL bytes and lone surrogates that would crash the
    # subsequent INSERT (PostgreSQL TEXT rejects 0x00).
    text = _sanitize_text_for_pg(text)
    return ExtractionResult(
        pages=[ExtractedPage(page_number=1, text=text)],
        mime_type="text/plain",
    )


def _extract_markdown(buf: bytes) -> ExtractionResult:
    """Markdown — treated as plain text (no rendering)."""
    return _extract_txt(buf)


def _extract_csv(buf: bytes) -> ExtractionResult:
    """CSV — kept as text. The chunker will split it sensibly."""
    text = decode_text(buf)
    text = _sanitize_text_for_pg(text)
    return ExtractionResult(
        pages=[ExtractedPage(page_number=1, text=text)],
        mime_type="text/csv",
    )


def _extract_xlsx(buf: bytes) -> ExtractionResult:
    """XLSX — each sheet as CSV text, one page per sheet."""
    pages = [
        ExtractedPage(page_number=number, text=_sanitize_text_for_pg(text))
        for number, text in enumerate(workbook_pages(buf), start=1)
    ]
    return ExtractionResult(
        pages=pages,
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _extract_docm(buf: bytes) -> ExtractionResult:
    """Word document with macros, which python-docx refuses only for its type."""
    from docx.opc.part import PartFactory
    from docx.package import Package
    from docx.parts.document import DocumentPart

    macro_type = "application/vnd.ms-word.document.macroEnabled.main+xml"
    PartFactory.part_type_for[macro_type] = DocumentPart
    part = Package.open(io.BytesIO(buf)).main_document_part
    if not isinstance(part, DocumentPart):
        raise ValueError(f"not a Word document: {part.content_type}")
    return _extract_docx(buf, part.document)


def _extract_docx(buf: bytes, document=None) -> ExtractionResult:
    """DOCX — text + embedded images.

    python-docx exposes paragraph runs and inline shapes. We concatenate
    paragraphs (preserving line breaks for chunker line numbering) and pull
    embedded images via the document's relationship part.
    """
    # NOTE: must import `Document` from the top-level `docx` package —
    # `from docx.document import Document` imports the *base class* which
    # requires a `part` arg and breaks on instantiation.
    from docx import Document as _DocxDocument

    doc = document or _DocxDocument(io.BytesIO(buf))

    # One page: DOCX has no native page concept. Malformed XML can hold NUL bytes.
    full_text = _sanitize_text_for_pg(word_text(doc))

    # Images — pull every image part referenced by the document.
    images: List[ExtractedImage] = []
    try:
        for rel in doc.part.rels.values():
            if "image" in rel.reltype:
                try:
                    blob = rel.target_part.blob
                    # Pick extension from the part's content type
                    content_type = rel.target_part.content_type or "image/png"
                    ext_map = {
                        "image/png": "PNG",
                        "image/jpeg": "JPEG",
                        "image/jpg": "JPEG",
                        "image/gif": "GIF",
                        "image/bmp": "BMP",
                        "image/tiff": "TIFF",
                        "image/webp": "WEBP",
                    }
                    fmt = ext_map.get(content_type, "PNG")
                    images.append(ExtractedImage(page_number=1, image_bytes=blob, format_hint=fmt))
                except Exception as inner:
                    _log("docx image extract failed: %s", inner)
    except Exception as e:
        _log("docx image rels walk failed: %s", e)

    return ExtractionResult(
        pages=[ExtractedPage(page_number=1, text=full_text)],
        images=images,
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def _pdf_pages_fallback(source: bytes | Path) -> List[ExtractedPage]:
    """Page texts of a PDF that PDFium cannot open: pdfplumber, then pypdf."""
    import pdfplumber
    from pypdf import PdfReader

    file = source if isinstance(source, Path) else io.BytesIO(source)
    pages: List[ExtractedPage] = []
    try:
        with pdfplumber.open(file) as pdf:
            for i, page in enumerate(pdf.pages, start=1):
                try:
                    page_text = page.extract_text() or ""
                except Exception as inner:
                    _log("pdfplumber page %d extract_text failed: %s", i, inner)
                    page_text = ""
                page_text = _sanitize_text_for_pg(page_text)
                pages.append(ExtractedPage(page_number=i, text=page_text))
            _log("pdf extract: pdfplumber got %d pages", len(pages))
    except Exception as e:
        _log("pdfplumber open failed: %s", e)
        # Fall back to pypdf for text-only
        try:
            reader = PdfReader(file)
            for i, page in enumerate(reader.pages, start=1):
                try:
                    page_text = page.extract_text() or ""
                except Exception as inner:
                    _log("pypdf page %d extract_text failed: %s", i, inner)
                    page_text = ""
                page_text = _sanitize_text_for_pg(page_text)
                pages.append(ExtractedPage(page_number=i, text=page_text))
            _log("pdf extract: pypdf fallback got %d pages", len(pages))
        except Exception as inner2:
            _log("pypdf fallback failed: %s", inner2)
            raise
    return pages


def _extract_pdf(source: bytes | Path) -> ExtractionResult:
    """PDF — text page-by-page (so citations can point at a page number)
    and embedded images.

    This function is SYNCHRONOUS and CPU-bound — it MUST be called via
    asyncio.to_thread() from the async digestion pipeline so it doesn't
    block the event loop.
    """
    pages: List[ExtractedPage] = []
    images: List[ExtractedImage] = []

    # Every page's text is sanitized: garbled PDF text streams hold NUL bytes
    # (0x00), which PostgreSQL TEXT columns reject.
    try:
        pages = [
            ExtractedPage(page_number=number, text=_sanitize_text_for_pg(text))
            for number, text in enumerate(pdf_pages(source), start=1)
        ]
        _log("pdf extract: pdfium got %d pages", len(pages))
    except Exception as e:
        _log("pdfium open failed: %s", e)
        pages = _pdf_pages_fallback(source)

    try:
        for picture in pdf_pictures(source):
            images.append(
                ExtractedImage(
                    page_number=picture.page_number,
                    image_bytes=picture.data,
                    format_hint=picture.format,
                    fills_page=picture.fills_page,
                )
            )
        _log("pdf extract: image walk got %d images", len(images))
    except Exception as e:
        _log("pdf image walk failed: %s", e)

    return ExtractionResult(pages=pages, images=images, mime_type="application/pdf")


def _extract_pptx(buf: bytes) -> ExtractionResult:
    """PPTX — slide text, notes and embedded pictures, one page per slide.

    Walks every shape on every slide (text, groups, tables, charts and
    SmartArt) plus the speaker-notes pane, so presentations become searchable with per-slide
    page numbers for citations.
    """
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    def pictures(shapes):
        for shape in shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from pictures(shape.shapes)
            elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                yield shape

    prs = Presentation(io.BytesIO(buf))
    pages: List[ExtractedPage] = []
    images: List[ExtractedImage] = []
    seen: set[bytes] = set()  # A logo is on every slide: keep it once
    for i, slide in enumerate(prs.slides, start=1):
        lines: List[str] = []
        try:
            lines.append(slide_text(slide))
        except Exception as inner:
            _log("pptx shape walk failed on slide %d: %s", i, inner)
        for picture in pictures(slide.shapes):
            try:
                image = picture.image
                if image.blob in seen:
                    continue
                if image.ext in {"png", "jpg", "jpeg", "gif", "bmp", "tiff", "webp"}:
                    seen.add(image.blob)
                    images.append(
                        ExtractedImage(page_number=i, image_bytes=image.blob, format_hint=image.ext)
                    )
            except Exception as inner:
                _log("pptx image extract failed on slide %d: %s", i, inner)
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text
                if notes.strip():
                    lines.append("[Notes] " + notes)
        except Exception as inner:
            _log("pptx notes read failed on slide %d: %s", i, inner)
        page_text = _sanitize_text_for_pg("\n".join(lines))
        pages.append(ExtractedPage(page_number=i, text=page_text))
    return ExtractionResult(
        pages=pages,
        images=images,
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


# Dispatch table — extension → extractor
_EXTRACTORS = {
    "txt": _extract_txt,
    "md": _extract_markdown,
    "markdown": _extract_markdown,
    "csv": _extract_csv,
    "tsv": _extract_csv,
    "xlsx": _extract_xlsx,
    "xls": _extract_xlsx,
    "xlsm": _extract_xlsx,
    "docx": _extract_docx,
    "docm": _extract_docm,
    "pdf": _extract_pdf,
    "pptx": _extract_pptx,
    "pptm": _extract_pptx,
}

# Formats that must be converted to a modern format by LibreOffice before
# the Python extractors can read them.
_LEGACY_CONVERSIONS = {
    ext: READ_AS[ext] for ext in ("doc", "xls", "ppt", "odt", "ods", "odp", "rtf")
}


def extract_content(buf: bytes | Path, filename: str) -> ExtractionResult:
    """Dispatch to the right extractor based on filename extension.

    SYNCHRONOUS — caller MUST wrap in asyncio.to_thread() to avoid
    blocking the event loop. See extract_content_async(). Only a PDF can be
    given as a path, and is then not held in memory.
    """
    ext = get_file_extension(filename)
    extractor = _EXTRACTORS.get(ext)
    if not extractor:
        # Unknown extension — try as plain text so at least something is
        # indexed. The user can see in the Brain page that the doc was
        # accepted; if extraction yields nothing usable, digestion will
        # create a single placeholder chunk.
        _log("no extractor for ext=%s, falling back to text", ext)
        return _extract_txt(buf)
    return extractor(buf)


async def extract_content_async(buf: bytes | Path, filename: str) -> ExtractionResult:
    """Async entry point the digestion pipeline uses.

    Runs the CPU-bound synchronous extractors (pdfplumber, pypdf,
    openpyxl, python-docx, python-pptx) in a worker thread via
    asyncio.to_thread() so the FastAPI event loop keeps serving other
    requests. Legacy binary formats (.doc/.xls/.ppt — no Python reader)
    are first converted to their modern equivalent by LibreOffice when
    it is available; without LibreOffice the user is told what to do. Files
    that only have such a name (HTML) are read as text.
    """
    await asyncio.to_thread(check_file, buf, filename)
    ext = get_file_extension(filename)
    target = _LEGACY_CONVERSIONS.get(ext)
    if target is not None:
        converted_buf, converted_name = await _convert_legacy_bytes(buf, filename, target)
        if converted_buf is not None:
            _log("legacy .%s converted to .%s for extraction", ext, target)
            buf, filename = converted_buf, converted_name
        elif buf.startswith(OLD_OFFICE):
            # Read as text, its binary content would be saved as gibberish.
            from app.services.documents import libreoffice

            raise UnreadableFile(DAMAGED if libreoffice.is_available() else OLD_FORMAT)
        elif ext in OPEN_DOCUMENT or buf.lstrip().startswith(b"{\\rtf"):
            from app.services.documents import libreoffice

            raise UnreadableFile(DAMAGED if libreoffice.is_available() else NEEDS_LIBREOFFICE)
        else:
            _log(
                "legacy .%s could not be converted (LibreOffice missing or "
                "conversion failed) — falling back to text extraction",
                ext,
            )
    try:
        return await asyncio.to_thread(extract_content, buf, filename)
    except Exception as e:
        _log("%s could not be read: %s: %s", filename, type(e).__name__, e)
        raise UnreadableFile(DAMAGED) from e


async def _convert_legacy_bytes(
    buf: bytes, filename: str, target_format: str
) -> tuple[Optional[bytes], str]:
    """Convert legacy office bytes (.doc/.xls/.ppt) to the modern format.

    Writes the bytes to a temp file, lets soffice convert it, and reads
    the result back. Returns (None, "") when LibreOffice is unavailable
    or the conversion fails. The temp dir is always cleaned up.
    """
    import shutil
    import tempfile

    from app.services.documents import libreoffice

    if not libreoffice.is_available():
        return None, ""

    tmp_dir = Path(tempfile.mkdtemp(prefix="rag_legacy_"))
    try:
        src = tmp_dir / ("source" + os.path.splitext(filename)[1])
        src.write_bytes(buf)
        converted = await libreoffice.convert_legacy_document(src, target_format, tmp_dir)
        if converted is None or converted == src:
            return None, ""
        out_bytes = await asyncio.to_thread(converted.read_bytes)
        out_name = (os.path.splitext(filename)[0] or "document") + "." + target_format
        return out_bytes, out_name
    except Exception as e:
        _log("legacy conversion of %s failed: %s", filename, e)
        return None, ""
    finally:
        await asyncio.to_thread(shutil.rmtree, tmp_dir, True)

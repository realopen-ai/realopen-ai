"""Reusable, ordered extraction snapshot, independent of embeddings."""

import asyncio
import hashlib
import json
import logging
import os
import uuid
import time
from pathlib import Path
from app.services.documents import ocr
from app.services.documents.file_check import DAMAGED, READ_AS, UnreadableFile, check_file
from app.services.retrieval.rag import MAX_PICTURE_PAGES, extract_content_async
from app.services.artifacts.sources import sections_for
import fitz

logger = logging.getLogger(__name__)

# A long scanned book takes minutes to read. Two pages are read at a time.
OCR_SECONDS = 20 * 60
_FEW_CHARACTERS = 30
_CAPTION_CHARACTERS = 400
UNREAD = "[This scanned page could not be read.]"


def _letters(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _is_picture(page) -> bool:
    """True when images cover most of the page, as in a scan."""
    covered = sum(abs(fitz.Rect(image["bbox"]) & page.rect) for image in page.get_image_info())
    return covered >= abs(page.rect) / 2


def _with_recognized(text: str, recognized: ocr.OCRResult) -> str | None:
    """The page with what OCR read, or None when that adds nothing."""
    if not recognized.text.strip():
        return None
    written, read = _letters(text), _letters(recognized.text)
    if len(text.strip()) >= _FEW_CHARACTERS:
        # Patterns in a photo behind the text are read as unsure, short words.
        found = [
            word
            for item in recognized.words
            if item["confidence"] >= 60 and (word := _letters(item["text"])) not in written
        ]
        if len("".join(found)) < _FEW_CHARACTERS:
            return None
    rest = [line for line in text.splitlines() if (key := _letters(line)) and key not in read]
    return "\n".join([recognized.text, *rest])


async def extract(
    buf: bytes, filename: str, language=None, progress=None, ocr_seconds: float | None = None
):
    """Read a file. *progress* receives "3/40" for each scanned page."""
    language = (
        language
        or os.environ.get("REALOPEN_OCR_LANGUAGE")
        or (
            await asyncio.to_thread(ocr.default_language)
            if filename.lower().endswith(".pdf")
            else "eng"
        )
    )
    if language not in {
        "eng",
        "fra",
        "ara",
        "eng+fra",
        "eng+ara",
        "fra+ara",
        "eng+fra+ara",
    }:
        raise ValueError("Unsupported OCR language")

    if len(buf) > 50 * 1024 * 1024:
        raise ValueError("Artifact extraction supports files up to 50 MB")
    await asyncio.to_thread(check_file, buf, filename)
    pictures: set[int] = set()
    has_images = False
    if filename.lower().endswith(".pdf"):

        def check_pages():
            nonlocal has_images
            with fitz.open(stream=buf, filetype="pdf") as pdf:
                if pdf.page_count > 500:
                    raise ValueError("PDF exceeds 500-page extraction limit")
                for number, page in enumerate(pdf, 1):
                    try:
                        has_images = has_images or bool(page.get_images())
                        if _is_picture(page):
                            pictures.add(number)
                    except Exception as error:
                        logger.warning("images of PDF page %d skipped: %s", number, error)

        try:
            await asyncio.to_thread(check_pages)
        except fitz.FileDataError as error:
            raise UnreadableFile(DAMAGED) from error
    result = await extract_content_async(buf, filename)
    methods, warnings, words = {}, [], {}
    if has_images and len(result.pages) > MAX_PICTURE_PAGES:
        warnings.append(f"Pictures are not read in PDFs over {MAX_PICTURE_PAGES} pages")
    if filename.lower().endswith(".pdf"):

        def render(page_number):
            with fitz.open(stream=buf, filetype="pdf") as pdf:
                if pdf.page_count > 500:
                    raise ValueError("PDF exceeds 500-page extraction limit")
                page = pdf[page_number - 1]
                scale = min(2, (20_000_000 / max(1, page.rect.width * page.rect.height)) ** 0.5)
                return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")

        deadline = time.monotonic() + (OCR_SECONDS if ocr_seconds is None else ocr_seconds)
        methods = {page.page_number: "native" for page in result.pages}
        scanned = [
            page
            for page in result.pages
            if len(page.text.strip())
            < (_CAPTION_CHARACTERS if page.page_number in pictures else _FEW_CHARACTERS)
        ]
        waiting = iter(scanned)
        unread, done = [], 0

        async def read_pages():
            nonlocal done
            for page in waiting:
                number = page.page_number
                if time.monotonic() >= deadline:
                    warnings.append(f"Page {number}: OCR time budget exceeded")
                    unread.append(page)
                    continue
                try:
                    recognized = await ocr.recognize(
                        await asyncio.to_thread(render, number), language
                    )
                    text = _with_recognized(page.text, recognized)
                    if text:
                        page.text = text
                        methods[number] = "ocr"
                        words[number] = recognized.words
                except Exception as exc:
                    # An unavailable OCR engine must not destroy native extraction.
                    warnings.append(f"Page {number}: OCR unavailable ({type(exc).__name__})")
                    unread.append(page)
                done += 1
                if progress:
                    progress(f"{done}/{len(scanned)}")

        await asyncio.gather(read_pages(), read_pages())
        if any(page.text.strip() for page in result.pages):
            # Say what is missing, so that nobody takes the rest for the whole file.
            for page in unread:
                if page.page_number in pictures:
                    page.text = f"{page.text}\n{UNREAD}".strip()
    # A page that gave its text needs no description of its scan or background.
    read = {
        page.page_number for page in result.pages if len(page.text.strip()) >= _CAPTION_CHARACTERS
    }
    result.images = [
        image for image in result.images if not (image.fills_page and image.page_number in read)
    ]
    ext = Path(filename).suffix.lower()
    ext = f".{READ_AS[ext[1:]]}" if ext[1:] in READ_AS else ext
    sections = []
    for page in result.pages:
        title = f"Page {page.page_number}"
        refs = {"page": page.page_number}
        if ext == ".pptx":
            refs = {"slide": page.page_number}
            title = f"Slide {page.page_number}"
        elif ext == ".xlsx":
            title = (
                page.text.splitlines()[0].removeprefix("# Sheet: ")
                if page.text
                else f"Sheet {page.page_number}"
            )
            refs = {"sheet": title}
        elif ext in {".txt", ".md", ".docx", ".csv"}:
            title = filename
            refs = {}
        if ext in {".md", ".docx"}:
            for part in sections_for(page.text, "report"):
                sections.append(
                    {
                        **part,
                        "id": f"part-{len(sections) + 1}",
                        "method": "native",
                        "ocr_words": [],
                    }
                )
            continue
        sections.append(
            {
                "id": f"part-{page.page_number}",
                "title": title,
                "content": page.text,
                **refs,
                "method": methods.get(page.page_number, "native"),
                "ocr_words": words.get(page.page_number, []),
            }
        )
    return result, {
        "hash": hashlib.sha256(buf).hexdigest(),
        "language": language,
        "sections": sections,
        "warnings": warnings,
        "schema_version": 1,
        "images": [
            {"index": index + 1, "page": image.page_number, "format": image.format_hint}
            for index, image in enumerate(result.images)
        ],
    }


def save_snapshot(path: Path, snapshot: dict):
    temporary = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)

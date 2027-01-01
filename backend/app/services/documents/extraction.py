"""Reusable, ordered extraction snapshot, independent of embeddings."""

import asyncio
import hashlib
import io
import json
import logging
import os
import uuid
import time
from pathlib import Path
from app.services.documents import ocr
from app.services.documents.file_check import DAMAGED, READ_AS, UnreadableFile, check_file
from app.services.documents.pdf_images import (
    MAX_PICTURES,
    each_page,
    is_empty,
    open_pdf,
    shown_pictures,
)
from app.services.documents.page_pictures import cut_pictures
from app.services.documents.formats import ExtractedImage, extract_content_async
from app.services.artifacts.excel_recalc import with_results
from app.services.artifacts.sources import sections_for
from PIL import Image

logger = logging.getLogger(__name__)

MAX_BYTES = 500 * 1024 * 1024
MAX_PDF_PAGES = 3000
# Shown to the user, who sees them in their language.
TOO_LARGE = "Documents can be up to 500 MB"
TOO_LONG = "PDFs can have up to 3000 pages"
# A long scanned book takes minutes to read. Two pages are read at a time.
OCR_SECONDS = 60 * 60
# From this many pages on, a scan is first searched with the text it came with.
DRAFT_PAGES = 40
_FEW_CHARACTERS = 30
_CAPTION_CHARACTERS = 400
UNREAD = "[This scanned page could not be read.]"


def sha256_of(source: bytes | Path) -> str:
    if not isinstance(source, Path):
        return hashlib.sha256(source).hexdigest()
    with open(source, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _letters(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _is_picture(page) -> bool:
    """True when images cover most of the page, as in a scan."""
    import fitz

    covered = sum(abs(fitz.Rect(image["bbox"]) & page.rect) for image in page.get_image_info())
    return covered >= abs(page.rect) / 2


def _is_scan(page) -> bool:
    """True when the text is hidden behind the picture it was recognized in.

    Printed text on a background picture is visible, and exact as it is.
    """
    hidden = shown = 0
    for span in page.get_texttrace():
        if span["type"] == 3:
            hidden += len(span["chars"])
        else:
            shown += len(span["chars"])
    return hidden > 9 * shown


def _pixels(data: bytes) -> int:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.width * image.height
    except Exception:
        return 0


def _scanned_picture(pdf, page) -> bytes | None:
    """The scan as it is stored, when it shows the whole page and is upright."""
    import fitz

    shown = [
        image
        for image in shown_pictures(page, page.get_images(full=True))
        if abs(fitz.Rect(image["bbox"]) & page.rect) > 0.01 * abs(page.rect)
    ]
    if len(shown) != 1 or page.rotation or not shown[0]["xref"]:
        return None
    image = shown[0]
    a, b, c, d = image["transform"][:4]
    ratio = (a / image["width"]) / (d / image["height"]) if d > 0 else 0
    if b or c or not 0.97 < ratio < 1.03 or abs(fitz.Rect(image["bbox"])) > 1.1 * abs(page.rect):
        return None
    if not 1000 <= max(image["width"], image["height"]) <= 4000:
        return None
    stored = pdf.extract_image(image["xref"])
    if stored.get("ext") != "jpeg" or stored.get("colorspace") not in (1, 3):
        return None
    return stored["image"]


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
    source: bytes | Path,
    filename: str,
    language=None,
    progress=None,
    ocr_seconds: float | None = None,
    draft: bool = False,
):
    """Read a file, from memory or from disk. *progress* receives "3/40" for each scanned page.

    With *draft*, the pages of a long scan that came with text are not read
    again. The snapshot then says "draft", and the caller reads them later.
    """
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

    size = source.stat().st_size if isinstance(source, Path) else len(source)
    if size > MAX_BYTES:
        raise ValueError(TOO_LARGE)
    # Only a PDF is large and can be read piece by piece.
    buf = source
    if isinstance(source, Path) and not filename.lower().endswith(".pdf"):
        buf = await asyncio.to_thread(source.read_bytes)
    await asyncio.to_thread(check_file, buf, filename)
    pictures: set[int] = set()
    scans: set[int] = set()
    if filename.lower().endswith(".pdf"):
        import fitz  # with the first PDF, to start with less memory

        def check_pages():
            with open_pdf(buf) as pdf:
                if pdf.page_count > MAX_PDF_PAGES:
                    raise ValueError(TOO_LONG)
            for number, page in enumerate(each_page(buf), 1):
                try:
                    if _is_picture(page):
                        pictures.add(number)
                        if ocr.default_engine.rereads_scans and _is_scan(page):
                            scans.add(number)
                except Exception as error:
                    logger.warning("images of PDF page %d skipped: %s", number, error)

        try:
            await asyncio.to_thread(check_pages)
        except fitz.FileDataError as error:
            raise UnreadableFile(DAMAGED) from error
    draft = draft and len(scans) >= DRAFT_PAGES
    if draft:
        scans.clear()
    if Path(filename).suffix.lower() in (".xlsx", ".xlsm"):
        try:
            buf = await with_results(buf)
        except Exception as error:  # the formulas are shown instead
            logger.warning("The formulas of a workbook were not calculated: %s", error)
    result = await extract_content_async(buf, filename)
    methods, warnings, words, cut = {}, [], {}, {}
    if filename.lower().endswith(".pdf"):

        def render(page_number):
            try:
                with open_pdf(buf) as pdf:
                    page = pdf[page_number - 1]
                    if page_number in scans and (picture := _scanned_picture(pdf, page)):
                        return picture
                    size = max(1, page.rect.width * page.rect.height)
                    scale = min(2, (20_000_000 / size) ** 0.5)
                    pixels = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                    return pixels.tobytes("png")
            finally:
                # Pictures of the pages before would stay in memory.
                fitz.TOOLS.store_shrink(100)

        deadline = time.monotonic() + (OCR_SECONDS if ocr_seconds is None else ocr_seconds)
        methods = {page.page_number: "native" for page in result.pages}
        scanned = [
            page
            for page in result.pages
            if page.page_number in scans
            or len(page.text.strip())
            < (_CAPTION_CHARACTERS if page.page_number in pictures else _FEW_CHARACTERS)
        ]
        # Looking for Arabic on every page takes twice as long: try a few.
        page_language = language
        if ocr.default_engine.rereads_scans and "+ara" in language and len(scanned) > 10:
            try:
                tried = [
                    await ocr.recognize(await asyncio.to_thread(render, page.page_number), "ara")
                    for page in scanned[len(scanned) // 10 :: len(scanned) // 5]
                ]
                if not any(ocr.has_arabic(result.text) for result in tried):
                    page_language = language.removesuffix("+ara")
            except Exception as error:
                logger.warning("languages of a scan could not be checked: %s", error)
        waiting = iter(scanned)
        unread, done = [], 0

        async def read_pages():
            nonlocal done
            for page in waiting:
                number = page.page_number
                stored = page.text if number in scans else ""
                if time.monotonic() >= deadline:
                    if len(stored.strip()) >= _CAPTION_CHARACTERS:
                        continue  # what the scanner read is better than nothing
                    warnings.append(f"Page {number}: OCR time budget exceeded")
                    unread.append(page)
                    continue
                try:
                    picture = await asyncio.to_thread(render, number)
                    recognized = await ocr.recognize(picture, page_language)
                    if page_language != language and len(_letters(recognized.text)) < 30:
                        recognized = await ocr.recognize(picture, language)
                    if len(_letters(recognized.text)) > 0.6 * len(_letters(stored)) > 0:
                        text = recognized.text
                    else:
                        text = _with_recognized(page.text, recognized)
                    if text:
                        page.text = text
                        methods[number] = "ocr"
                        words[number] = recognized.words
                    if number in pictures and len(page.text.strip()) >= _CAPTION_CHARACTERS:
                        # The page itself is not described when it has its text.
                        cut[number] = await asyncio.to_thread(
                            cut_pictures, picture, recognized.words
                        )
                except Exception as exc:
                    # An unavailable OCR engine must not destroy native extraction.
                    if len(stored.strip()) < _CAPTION_CHARACTERS:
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
    kept = [
        image for image in result.images if not (image.fills_page and image.page_number in read)
    ]
    kept += [
        ExtractedImage(page_number=number, image_bytes=data, format_hint="JPEG")
        for number in sorted(cut)
        for data in cut[number]
    ]
    shown = await asyncio.to_thread(
        lambda: [image for image in kept if not is_empty(image.image_bytes)]
    )
    if cut:
        # With too many, the largest say the most, and come from the whole document.
        shown = sorted(shown, key=lambda image: _pixels(image.image_bytes), reverse=True)
        shown = sorted(shown[:MAX_PICTURES], key=lambda image: image.page_number)
    result.images = shown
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
        "hash": await asyncio.to_thread(sha256_of, buf),
        "language": language,
        "sections": sections,
        "warnings": warnings,
        "schema_version": 1,
        "draft": draft,
        "images": [
            {"index": index + 1, "page": image.page_number, "format": image.format_hint}
            for index, image in enumerate(result.images)
        ],
    }


def save_snapshot(path: Path, snapshot: dict):
    temporary = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)

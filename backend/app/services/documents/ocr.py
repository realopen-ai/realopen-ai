"""Local, engine-neutral OCR. No network/model calls; bounded subprocesses."""

import asyncio
import csv
import io
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from base64 import b64decode
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from PIL import Image

from app.services.documents.scan_tables import Line, arrange, arrange_words


@dataclass
class OCRResult:
    text: str
    engine: str
    language: str
    words: list[dict] = field(default_factory=list)


class OCREngine(Protocol):
    # Better than the text that scanners store behind their pictures
    rereads_scans: bool

    def languages(self) -> set[str]: ...

    def recognize(self, image: bytes, language: str) -> OCRResult: ...


def installed_languages() -> set[str]:
    """Query actual trained-data availability, not just engine installation."""
    if not shutil.which("tesseract"):
        return set()
    try:
        result = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return {
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip() in {"eng", "fra", "ara"}
        }
    except (OSError, subprocess.SubprocessError):
        return set()


def has_arabic(text: str) -> bool:
    """More than a few letters: a stain or a drawing can look like one."""
    return sum("\u0600" <= char <= "\u06ff" and char.isalpha() for char in text) >= 10


def default_language() -> str:
    installed = default_engine.languages()
    return (
        "+".join(language for language in ("eng", "fra", "ara") if language in installed) or "eng"
    )


class TesseractEngine:
    rereads_scans = False

    def languages(self) -> set[str]:
        return installed_languages()

    def recognize(self, image: bytes, language: str = "eng") -> OCRResult:
        if not shutil.which("tesseract"):
            raise RuntimeError("Tesseract is not installed")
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
        with Image.open(io.BytesIO(image)) as picture:
            if picture.width * picture.height > 20_000_000:
                raise ValueError("OCR image exceeds pixel limit")
            with tempfile.TemporaryDirectory(prefix="realopen-ocr-") as tmp:
                path = Path(tmp) / "page.png"
                picture.convert("RGB").save(path)
                result = subprocess.run(
                    ["tesseract", str(path), "stdout", "-l", language, "tsv"],
                    capture_output=True,
                    timeout=60,
                    check=True,
                )
        words, lines = [], {}
        for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t"):
            if not row.get("text", "").strip():
                continue
            word = {
                "text": row["text"],
                "confidence": float(row["conf"]),
                "box": [int(row[k]) for k in ("left", "top", "width", "height")],
            }
            words.append(word)
            key = tuple(row[k] for k in ("page_num", "block_num", "par_num", "line_num"))
            lines.setdefault(key, []).append(
                Line(row["text"], *word["box"], confidence=word["confidence"])
            )
        return OCRResult(
            arrange_words(list(lines.values())),
            "tesseract",
            language,
            words,
        )


class MacEngine:
    """The text recognition of macOS: faster and more exact than Tesseract."""

    rereads_scans = True
    # The order matters: Arabic is only read when it comes first. Other
    # languages then lose accents and words.
    _CODES = {"ara": "ar-SA", "fra": "fr-FR", "eng": "en-US"}

    def languages(self) -> set[str]:
        import Vision

        request = Vision.VNRecognizeTextRequest.alloc().init()
        supported, _ = request.supportedRecognitionLanguagesAndReturnError_(None)
        return {name for name, code in self._CODES.items() if code in (supported or ())}

    def recognize(self, image: bytes, language: str = "eng") -> OCRResult:
        result = self._read(image, language)
        others = [name for name in language.split("+") if name != "ara"]
        if "ara" in language and others and not has_arabic(result.text):
            return self._read(image, "+".join(others))
        return result

    def _read(self, image: bytes, language: str) -> OCRResult:
        import objc
        import Vision
        from Foundation import NSData

        wanted = language.split("+")
        if not set(wanted) <= set(self._CODES):
            raise ValueError("Unsupported OCR language")
        with Image.open(io.BytesIO(image)) as picture:
            width, height = picture.size
            if width * height > 20_000_000:
                raise ValueError("OCR image exceeds pixel limit")
        words, lines = [], []
        with objc.autorelease_pool():
            request = Vision.VNRecognizeTextRequest.alloc().init()
            request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
            request.setRecognitionLanguages_(
                [code for name, code in self._CODES.items() if name in wanted]
            )
            request.setUsesLanguageCorrection_(True)
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
                NSData.dataWithBytes_length_(image, len(image)), None
            )
            done, error = handler.performRequests_error_([request], None)
            if not done:
                raise RuntimeError(f"Text recognition failed: {error}")
            for found in request.results() or ():
                best = found.topCandidates_(1)[0]
                text = str(best.string())
                area = found.boundingBox()  # shares of the picture, from below
                box = [
                    round(area.origin.x * width),
                    round((1 - area.origin.y - area.size.height) * height),
                    round(area.size.width * width),
                    round(area.size.height * height),
                ]
                left, right = found.topLeft(), found.topRight()
                across = (right.x - left.x) * width
                slope = (left.y - right.y) * height / across if across > 0 else 0.0
                lines.append(Line(text, *box, slope))
                # The box of its line is close enough for each word.
                words += [
                    {"text": word, "confidence": best.confidence() * 100, "box": box}
                    for word in text.split()
                ]
        return OCRResult(arrange(lines), "macos", language, words)


def _best_engine() -> OCREngine:
    if sys.platform == "darwin" and importlib.util.find_spec("Vision"):
        return MacEngine()
    return TesseractEngine()


_slots = asyncio.Semaphore(2)
default_engine: OCREngine = _best_engine()
MAX_IMAGE_BYTES = 20 * 1024 * 1024


async def recognize(image: bytes, language="eng", *, engine: OCREngine | None = None):
    if len(image) > MAX_IMAGE_BYTES:
        raise ValueError("OCR image exceeds byte limit")
    async with _slots:
        if engine is None and isinstance(default_engine, MacEngine):
            # It stays in the memory of the program that used it once. Tesseract
            # is a program of its own already.
            from app.services.documents import reader

            if reader.enabled():
                return await reader.recognize(image, language)
        return await asyncio.to_thread((engine or default_engine).recognize, image, language)


async def recognize_attachment(image_base64: str, language: str) -> OCRResult:
    """Recognize a chat attachment with or without a data URI prefix."""
    if image_base64.startswith("data:"):
        image_base64 = image_base64.partition(",")[2]
    if len(image_base64) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise ValueError("OCR image exceeds byte limit")
    image = await asyncio.to_thread(b64decode, image_base64, validate=True)
    return await recognize(image, language)

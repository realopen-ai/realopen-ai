"""Descriptions of the pictures in a document, which search relies on."""

import uuid

import httpx
import pytest

from app.services.documents import ocr
from app.services.documents import formats
from app.services.retrieval import rag


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ("A diagram of a human heart with labels: " + "A, " * 200 + "A", "A diagram of a human"),
        ("!!!IMAGE!!!", ""),
        ("[0.0, 0.17, 0.99, 0.83]", ""),
        ("", ""),
        ("رسم يوضح شرايين القلب", "رسم يوضح شرايين القلب"),
        ("Sales grew, and grew, and grew again in Q3.", "Sales grew, and grew, and grew again"),
    ],
)
def test_noise_is_not_a_description(answer, kept):
    result = rag._meaningful(answer)
    assert result.startswith(kept) and bool(result) == bool(kept)
    assert len(result) < 80


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "short"), [("moondream:1.8b", True), ("me/moondream:v2", True), ("llava:7b", False)]
)
async def test_moondream_gets_a_short_instruction(monkeypatch, model, short):
    sent = []

    class Client:
        def __init__(self, **options):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json):
            sent.append(json)
            answer = {"message": {"content": "A drawing of the human heart."}}
            return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(rag.httpx, "AsyncClient", Client)
    monkeypatch.setattr(rag, "_normalize_image", lambda data, size: data)
    monkeypatch.setattr(type(rag.settings), "resolve_model", lambda self, role: model)
    assert await rag.describe_image_with_vision(b"picture") == "A drawing of the human heart."
    instruction = sent[0]["messages"][0]["content"]
    assert (instruction == "Describe this image.") is short
    assert sent[0]["options"]["num_predict"] == 500


def _words(*words):
    return [{"text": text, "confidence": confidence} for text, confidence in words]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("words", "kept"),
    [
        (_words(("Aorta", 96), ("Left", 91), ("ventricle", 88)), True),
        (_words(("|", 20), ("~a", 30), ("Exit", 90)), False),  # a photo
        (_words(("ok", 95)), False),
        ([], False),
    ],
)
async def test_the_labels_of_a_picture_are_saved_with_it(monkeypatch, words, kept):
    text = " ".join(word["text"] for word in words)

    async def recognize(image, language, *, engine=None):
        return ocr.OCRResult(text, "fake", language, words)

    async def save(*args):
        return "images/1.png"

    monkeypatch.setattr(ocr, "recognize", recognize)
    monkeypatch.setattr(ocr, "default_language", lambda: "eng")
    monkeypatch.setattr(rag, "_normalize_image", lambda data, size: data)
    monkeypatch.setattr(rag, "save_image_file_async", save)
    image = formats.ExtractedImage(image_bytes=b"picture", page_number=3, format_hint="PNG")
    chunk = await rag.save_extracted_image_chunk(image, uuid.uuid4(), "a.pdf", 0, 0, "A drawing.")
    expected = "[Image on page 3 of a.pdf]\nA drawing."
    assert chunk.text == expected + (f"\nText in the image:\n{text}" if kept else "")


@pytest.mark.asyncio
async def test_a_picture_is_kept_without_text_recognition(monkeypatch):
    async def recognize(*args, **options):
        raise FileNotFoundError("tesseract")

    monkeypatch.setattr(ocr, "recognize", recognize)
    monkeypatch.setattr(rag, "_normalize_image", lambda data, size: data)
    assert await rag.text_in_picture(b"picture") == ""

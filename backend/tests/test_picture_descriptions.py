"""Descriptions of the pictures in a document, which search relies on."""

import httpx
import pytest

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

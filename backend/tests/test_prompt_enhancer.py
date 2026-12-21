"""Local routing, bounded rewriting and direct API failure behavior."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import images
from app.services.images import prompt_enhancer as enhancer


@pytest.fixture
def chat(monkeypatch):
    monkeypatch.setattr(
        enhancer.model_prefs, "resolve_task_model", AsyncMock(return_value="qwen3.5:4b-mlx")
    )
    monkeypatch.setattr(enhancer.model_prefs, "default_task_model", lambda task: "local-default")
    call = AsyncMock(
        return_value={
            "message": {
                "content": json.dumps({"prompt": "A watercolor painting of two red foxes in snow."})
            }
        }
    )
    monkeypatch.setattr(enhancer.providers, "chat_once", call)
    return call


@pytest.mark.asyncio
async def test_bounded_local_rewrite_keeps_source_as_data(chat):
    source = 'لوحة مائية لثعلبين، مع النص "Bonjour"'
    result = await enhancer.enhance(source)
    assert result["model"] == "qwen3.5:4b-mlx"
    args, kwargs = chat.call_args
    assert args[1][-1] == {"role": "user", "content": source}
    assert kwargs["options"] == {"temperature": 0.3, "num_predict": 384}
    assert kwargs["keep_alive"] == 0
    assert kwargs["think"] is False
    assert kwargs["timeout"] == 90
    assert "tools" not in kwargs


@pytest.mark.asyncio
async def test_cloud_preference_uses_local_profile_default(chat, monkeypatch):
    monkeypatch.setattr(enhancer.model_prefs, "resolve_task_model", AsyncMock(return_value="cloud"))
    monkeypatch.setattr(
        enhancer.providers, "provider_of", lambda model: "groq" if model == "cloud" else "ollama"
    )
    await enhancer.enhance("a red mug")
    assert chat.call_args.args[0] == "local-default"


@pytest.mark.asyncio
async def test_no_local_fallback_does_not_send_request(chat, monkeypatch):
    monkeypatch.setattr(enhancer.providers, "provider_of", lambda model: "groq")
    with pytest.raises(ValueError, match="local chat model"):
        await enhancer.enhance("a red mug")
    chat.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        "null",
        "{}",
        '{"prompt":false}',
        '{"prompt":" "}',
        json.dumps({"prompt": "x" * 4001}),
    ],
)
async def test_invalid_suggestion_is_never_applied(chat, content):
    chat.return_value = {"message": {"content": content}}
    with pytest.raises(ValueError, match="usable suggestion"):
        await enhancer.enhance("a red mug")


@pytest.mark.asyncio
async def test_truncated_suggestion_is_rejected(chat):
    chat.return_value["done_reason"] = "length"
    with pytest.raises(ValueError, match="cut short"):
        await enhancer.enhance("a red mug")


@pytest.mark.asyncio
async def test_empty_prompt_never_calls_model(chat):
    with pytest.raises(ValueError):
        await enhancer.enhance("   ")
    chat.assert_not_awaited()


def client():
    app = FastAPI()
    app.include_router(images.router)
    return TestClient(app)


def test_api_has_no_image_generation_side_effect(chat, monkeypatch):
    worker = AsyncMock()
    monkeypatch.setattr(images.image_gen, "generate", worker)
    response = client().post("/images/enhance-prompt", json={"prompt": "a red mug"})
    assert response.status_code == 200
    assert response.json()["prompt"].startswith("A watercolor")
    worker.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [{"prompt": ""}, {"prompt": "x" * 4001}, {"prompt": 12}, {"prompt": "mug", "model": "cloud"}],
)
def test_api_rejects_bad_requests(chat, body):
    assert client().post("/images/enhance-prompt", json=body).status_code == 422
    chat.assert_not_awaited()


def test_api_translates_connection_failure(chat):
    chat.side_effect = httpx.ConnectError("internal connection details")
    response = client().post("/images/enhance-prompt", json={"prompt": "a red mug"})
    assert response.status_code == 503
    assert "Please try again" in response.json()["detail"]
    assert "internal" not in response.text


@pytest.mark.asyncio
async def test_disconnect_cancels_provider_request(monkeypatch):
    cancelled = asyncio.Event()

    async def slow(prompt):
        try:
            await asyncio.sleep(30)
        finally:
            cancelled.set()

    monkeypatch.setattr(enhancer, "enhance", slow)
    request = AsyncMock()
    request.is_disconnected.side_effect = [False, True]
    with pytest.raises(images.HTTPException) as exc:
        await images.enhance_prompt(images.EnhancePromptRequest(prompt="a mug"), request)
    assert exc.value.status_code == 499
    assert cancelled.is_set()

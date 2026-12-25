"""Provider extraction keeps lazy dependencies, API contracts and orchestration."""

import json
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from app.services.web import search
from app.services.web.providers import google, wikipedia


def test_importing_providers_does_not_load_optional_arxiv_runtime():
    code = """
import json, sys
sys.path.insert(0, sys.argv[1])
from app.services.web import search
print(json.dumps({'optional_loaded': 'arxiv' in sys.modules, 'providers': [name for name in ('arxiv', 'degoog', 'google', 'searxng', 'wikipedia') if callable(getattr(getattr(search, name), 'search_' + name))]}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(Path(__file__).parents[1])],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    assert json.loads(result.stdout) == {
        "optional_loaded": False,
        "providers": ["arxiv", "degoog", "google", "searxng", "wikipedia"],
    }


@pytest.mark.asyncio
async def test_provider_modules_run_concurrently_and_keep_interleaving(monkeypatch):
    import asyncio

    started = []
    all_started = asyncio.Event()
    order = ["degoog", "searxng", "arxiv", "wikipedia", "google"]
    for name in order:

        async def provider(query, _name=name, **kwargs):
            assert query == "query"
            started.append(_name)
            if len(started) == len(order):
                all_started.set()
            await asyncio.wait_for(all_started.wait(), 2)
            titles = [_name + str(i) for i in (1, 2)]
            return _name, [{"title": t, "url": f"https://example.org/{t}"} for t in titles]

        monkeypatch.setattr(getattr(search, name), "search_" + name, provider)
    monkeypatch.setattr(search, "_max_total_results", lambda: 8)
    result = await search.search("query", {name: {"enabled": True} for name in order})
    assert result["errors"] == [] and not result["no_providers"]
    assert set(result["by_provider"]) == set(order)
    assert [item["title"] for item in result["results"]] == [name + "1" for name in order] + [
        name + "2" for name in order[:3]
    ]


@pytest.mark.asyncio
async def test_wikipedia_module_keeps_language_limit_and_snippet_cleanup(monkeypatch):
    original = httpx.AsyncClient

    def respond(request):
        assert request.url.host == "fr.wikipedia.org"
        assert request.url.params["srlimit"] == "1"
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {"title": "A title", "snippet": "A <span>match</span>"},
                        {"title": "ignored"},
                    ]
                }
            },
        )

    monkeypatch.setattr(
        wikipedia.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    name, values = await wikipedia.search_wikipedia("query", language="fr", max_results=1)
    assert name == "wikipedia" and values == [
        {
            "provider": "Wikipedia",
            "title": "A title",
            "url": "https://fr.wikipedia.org/wiki/A_title",
            "snippet": "A match",
        }
    ]


@pytest.mark.asyncio
async def test_google_module_keeps_credentials_and_rejection_details(monkeypatch):
    from app.services import secrets

    monkeypatch.setattr(secrets, "get_secret", lambda *args: "fixture-key")
    original = httpx.AsyncClient

    def respond(request):
        assert request.url.params["key"] == "fixture-key"
        assert request.url.params["cx"] == "fixture-cse"
        assert request.url.params["num"] == "10"
        return httpx.Response(403, json={"error": {"message": "API not enabled"}})

    monkeypatch.setattr(
        google.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(RuntimeError, match="API not enabled"):
        await google.search_google("query", cse_id="fixture-cse", max_results=25)

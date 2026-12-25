"""Search in the language of the query, and use each result place once."""

import httpx
import pytest

from app.services.web import search as web_search
from app.services.web.query_language import query_language


@pytest.mark.parametrize(
    "query,language",
    [
        ("best laptops 2026", "en"),
        ("python list comprehension", "en"),
        ("horaires des trains Casablanca Rabat", "fr"),
        ("Grand Prix results 2026", "en"),
        ("Des Moines weather", "en"),
        ("comment nettoyer une cafetière", "fr"),
        ("prix de l'iPhone au Maroc", "fr"),
        ("résumé café", "auto"),
        ("élection présidentielle à Paris", "fr"),
        ("أسعار الذهب اليوم", "ar"),
        ("سعر iPhone 17", "ar"),
        ("погода в Москве", "auto"),
    ],
)
def test_the_language_comes_from_the_query(query, language):
    assert query_language(query) == language


def serve(monkeypatch, module, body):
    asked = []
    original = httpx.AsyncClient

    def respond(request):
        asked.append(request.url)
        return httpx.Response(200, json=body)

    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(respond), **kw),
    )
    return asked


@pytest.mark.asyncio
async def test_searxng_is_asked_in_the_language_of_the_query(monkeypatch):
    asked = serve(monkeypatch, web_search.searxng, {"results": []})
    await web_search.searxng.search_searxng("أسعار الذهب اليوم")
    assert asked[0].params["language"] == "ar"


@pytest.mark.asyncio
async def test_wikipedia_addresses_and_text_are_readable(monkeypatch):
    hit = {"title": "Who's Afraid? & more", "snippet": "&quot;A&quot; <b>play</b> &amp; film"}
    asked = serve(monkeypatch, web_search.wikipedia, {"query": {"search": [hit]}})
    _, results = await web_search.wikipedia.search_wikipedia("play")
    assert results[0]["snippet"] == '"A" play & film'
    assert results[0]["url"] == "https://en.wikipedia.org/wiki/Who%27s_Afraid%3F_%26_more"
    await web_search.wikipedia.search_wikipedia("تاريخ المغرب")
    assert asked[1].host == "ar.wikipedia.org"


def test_a_page_takes_one_place():
    urls = [
        "https://www.example.org/a/",
        "http://example.org/a#part",
        "https://example.org/a?page=2",
        "https://example.org/a#/guide",
        "",
        "",
    ]
    kept = web_search.without_repeats([{"url": url} for url in urls])
    assert [result["url"] for result in kept] == [urls[0], urls[2], urls[3], "", ""]

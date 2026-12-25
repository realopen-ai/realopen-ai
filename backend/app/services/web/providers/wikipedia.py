"""Wikipedia search provider."""

import html
import re
from urllib.parse import quote

import httpx
from ..wikimedia import USER_AGENT
from ..query_language import query_language


async def search_wikipedia(query: str, language: str = "en", max_results: int = 3) -> tuple:
    """Query the MediaWiki search API."""
    lang = (language or "en").strip().lower() or "en"
    if query_language(query) == "ar":
        lang = "ar"  # Wikipedia in another alphabet finds next to nothing
    url = f"https://{lang}.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": max(1, int(max_results)),
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

    results = []
    for item in ((data.get("query") or {}).get("search") or [])[: max(1, int(max_results))]:
        title = item.get("title", "")
        snippet = html.unescape(re.sub(r"<[^>]+>", "", item.get("snippet", "")))[:400]
        if title:
            results.append(
                {
                    "provider": "Wikipedia",
                    "title": title,
                    "url": f"https://{lang}.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="/:(),_"),
                    "snippet": snippet,
                }
            )
    return ("wikipedia", results)

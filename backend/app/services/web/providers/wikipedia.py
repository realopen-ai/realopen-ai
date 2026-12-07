"""Wikipedia search provider."""

import re
import httpx
from ._common import _HEADERS


async def search_wikipedia(query: str, language: str = "en", max_results: int = 3) -> tuple:
    """Query the MediaWiki search API."""
    lang = (language or "en").strip().lower() or "en"
    url = f"https://{lang}.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": max(1, int(max_results)),
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=15.0, headers=_HEADERS, follow_redirects=True) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

    results = []
    for item in ((data.get("query") or {}).get("search") or [])[: max(1, int(max_results))]:
        title = item.get("title", "")
        snippet = re.sub(r"<[^>]+>", "", item.get("snippet", ""))[:400]
        if title:
            results.append(
                {
                    "provider": "Wikipedia",
                    "title": title,
                    "url": f"https://{lang}.wikipedia.org/wiki/" + title.replace(" ", "_"),
                    "snippet": snippet,
                }
            )
    return ("wikipedia", results)

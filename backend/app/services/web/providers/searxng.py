"""Searxng search provider."""

from typing import Optional
import httpx
from ._common import _HEADERS
from ..query_language import query_language
from ..search_services import provider_url


async def search_searxng(
    query: str,
    base_url: Optional[str] = None,
    max_results: int = 5,
    timeout_s: float = 15.0,
) -> tuple:
    """Query the SearXNG API and return parsed results."""
    url = f"{provider_url('searxng', base_url).rstrip('/')}/search"
    params = {
        "q": query,
        "format": "json",
        "categories": "general",
        "language": query_language(query),
    }

    async with httpx.AsyncClient(
        timeout=timeout_s,
        headers={
            **_HEADERS,
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
            "X-Forwarded-For": "127.0.0.1",
            "X-Real-IP": "127.0.0.1",
        },
        follow_redirects=True,
    ) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

    results = []
    for item in data.get("results", [])[: max(1, int(max_results))]:
        results.append(
            {
                "provider": "SearXNG",
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("content", ""),
            }
        )
    if not results and data.get("unresponsive_engines"):
        failures = []
        for failure in data["unresponsive_engines"]:
            if isinstance(failure, (list, tuple)) and len(failure) >= 2:
                failures.append(f"{failure[0]}: {failure[1]}")
        detail = "; ".join(failures) or "upstream engines unavailable"
        raise RuntimeError(
            f"SearXNG returned no results with engine failures ({detail}). "
            "Check engine diagnostics or enable another search provider. "
            "This does not establish that no matching information exists."
        )
    return ("searxng", results)

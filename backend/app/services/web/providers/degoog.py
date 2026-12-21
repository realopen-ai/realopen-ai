"""Degoog search provider."""

from typing import Optional
from urllib.parse import urlsplit
import httpx
from ..search_services import provider_url


async def search_degoog(
    query: str,
    base_url: Optional[str] = None,
    max_results: int = 5,
    timeout_s: float = 20.0,
) -> tuple:
    """Use Degoog's native JSON API; engines are managed by the instance."""
    url = f"{provider_url('degoog', base_url).rstrip('/')}/api/search"
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        response = await client.get(
            url,
            params={"q": query, "type": "web"},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"Degoog search failed: {data['error']}")
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise RuntimeError("Degoog returned an invalid search response")

    results = []
    for item in data["results"]:
        if not isinstance(item, dict):
            continue
        title, link = item.get("title"), item.get("url")
        if not isinstance(title, str) or not title.strip() or not isinstance(link, str):
            continue
        try:
            parsed = urlsplit(link)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
        except ValueError:
            continue
        snippet = item.get("snippet")
        result = {
            "provider": "Degoog",
            "title": title.strip(),
            "url": link,
            "snippet": snippet if isinstance(snippet, str) else "",
        }
        sources = item.get("sources")
        if isinstance(sources, list):
            result["engines"] = [s for s in sources if isinstance(s, str)]
        results.append(result)
        if len(results) >= max(1, int(max_results)):
            break

    if not results:
        timings = data.get("engineTimings")
        if timings == []:
            raise RuntimeError(
                "Degoog has no active web engines. Install and enable engines "
                "in the Degoog setup wizard."
            )
        if (
            isinstance(timings, list)
            and timings
            and all(
                isinstance(t, dict)
                and (t.get("errorReason") or t.get("status") not in {None, "ok"})
                for t in timings
            )
        ):
            raise RuntimeError("Degoog web engines failed; check its engine diagnostics")
    return ("degoog", results)

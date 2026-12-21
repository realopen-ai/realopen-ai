"""Google search provider."""

import httpx
from ._common import _HEADERS


def _google_error_detail(body: str) -> str:
    """Extract the human-readable message from a Google error payload."""
    try:
        import json

        data = json.loads(body)
        return (data.get("error") or {}).get("message") or "invalid credentials"
    except Exception:
        return "invalid credentials"


async def search_google(query: str, cse_id: str = "", max_results: int = 5) -> tuple:
    """Query the Google Programmable Search JSON API.

    Requires the API key (secret store: use_websearch/google_api_key)
    and a CSE id (custom configuration).
    """
    from app.services import secrets as secret_store

    api_key = secret_store.get_secret("use_websearch", "google_api_key")
    if not api_key:
        raise RuntimeError("Google Search is enabled but no API key is configured")
    if not cse_id:
        raise RuntimeError("Google Search is enabled but no CSE id is configured")

    url = "https://www.googleapis.com/customsearch/v1"
    params = {
        "key": api_key,
        "cx": cse_id,
        "q": query,
        "num": min(10, max(1, int(max_results))),
    }
    async with httpx.AsyncClient(timeout=15.0, headers=_HEADERS, follow_redirects=True) as client:
        response = await client.get(url, params=params)
        if response.status_code in (400, 401, 403):
            detail = _google_error_detail(response.text)
            raise RuntimeError(f"Google Search rejected the request: {detail}")
        response.raise_for_status()
        data = response.json()

    results = []
    for item in (data.get("items") or [])[: max(1, int(max_results))]:
        results.append(
            {
                "provider": "Google",
                "title": item.get("title", ""),
                "url": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            }
        )
    return ("google", results)

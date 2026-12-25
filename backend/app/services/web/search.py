"""Configure search providers, run them concurrently, and merge their results.

Provider implementations live in ``web/providers/``. Configuration remains in
Brain → Tools; provider failures are isolated and results are interleaved under
the configured overall cap. Optional provider dependencies load only on use.
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from .providers import arxiv, degoog, google, searxng, wikipedia

logger = logging.getLogger(__name__)
MAX_TOTAL_RESULTS = 8

# ── Provider matrix: read config → run enabled providers ───────────


def _providers_config() -> Dict[str, Any]:
    """The persisted provider matrix (Brain ▸ Tools ▸ Web Search).

    Local import: keeps this service importable from the tool module
    during package initialization without circular imports.
    """
    from app.agent.tools import config_store

    cfg = config_store.get_tool_config("use_websearch") or {}
    return (cfg.get("custom") or {}).get("providers") or {}


def _max_total_results() -> int:
    """The configured overall result cap (custom.max_total_results).

    Falls back to MAX_TOTAL_RESULTS when unset — legacy rows self-heal
    at read time via the config-store merge, so this only covers
    direct callers bypassing the store (tests).
    """
    from app.agent.tools import config_store

    cfg = config_store.get_tool_config("use_websearch") or {}
    try:
        value = int((cfg.get("custom") or {}).get("max_total_results", MAX_TOTAL_RESULTS))
    except (TypeError, ValueError):
        return MAX_TOTAL_RESULTS
    return max(1, min(60, value))


async def search(query: str, providers_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run every enabled provider in parallel and merge the results.

    Returns a dict::

        {
            "results":     [ capped, interleaved result dicts ],
            "by_provider": { provider_name: [result dicts] },
            "errors":      [ provider error messages ],
            "no_providers": bool,
        }

    ``providers_cfg`` overrides the persisted configuration (used by
    tests); when None the config store (PostgreSQL-backed) is read.
    """
    if providers_cfg is None:
        providers_cfg = _providers_config()
    providers_cfg = providers_cfg or {}
    max_total = _max_total_results()

    search_tasks = []

    degoog_config = providers_cfg.get("degoog", {})
    if degoog_config.get("enabled", False):
        search_tasks.append(
            degoog.search_degoog(
                query,
                base_url=degoog_config.get("base_url"),
                max_results=degoog_config.get("max_results", 5),
                timeout_s=degoog_config.get("timeout_s", 20),
            )
        )

    searxng_config = providers_cfg.get("searxng", {})
    if searxng_config.get("enabled", True):
        search_tasks.append(
            searxng.search_searxng(
                query,
                base_url=searxng_config.get("base_url"),
                max_results=searxng_config.get("max_results", 5),
                timeout_s=searxng_config.get("timeout_s", 15),
            )
        )

    arxiv_config = providers_cfg.get("arxiv", {})
    if arxiv_config.get("enabled", False):
        search_tasks.append(
            arxiv.search_arxiv(
                query,
                subject=arxiv_config.get("subject", ""),
                max_results=arxiv_config.get("max_results", 5),
                sort_by=arxiv_config.get("sort_by", "relevance"),
            )
        )

    wikipedia_config = providers_cfg.get("wikipedia", {})
    if wikipedia_config.get("enabled", False):
        search_tasks.append(
            wikipedia.search_wikipedia(
                query,
                language=wikipedia_config.get("language", "en"),
                max_results=wikipedia_config.get("max_results", 3),
            )
        )

    google_config = providers_cfg.get("google", {})
    if google_config.get("enabled", False):
        search_tasks.append(
            google.search_google(
                query,
                cse_id=google_config.get("cse_id", ""),
                max_results=google_config.get("max_results", 5),
            )
        )

    if not search_tasks:
        return {
            "results": [],
            "by_provider": {},
            "errors": [],
            "no_providers": True,
        }

    # Run all enabled providers concurrently; a failing provider is
    # skipped (its peers still answer). When EVERY provider fails the
    # errors are surfaced to the agent.
    gathered = await asyncio.gather(*search_tasks, return_exceptions=True)
    by_provider: Dict[str, List[Dict]] = {}
    errors: List[str] = []
    for outcome in gathered:
        if isinstance(outcome, Exception):
            logger.warning("Web search provider failed: %s", outcome)
            errors.append(str(outcome))
            continue
        provider_name, results = outcome
        if results:
            by_provider[provider_name] = results

    results = without_repeats(interleave(by_provider))[:max_total]
    return {
        "results": results,
        "by_provider": by_provider,
        "errors": errors,
        "no_providers": False,
    }


# ── Result merging / formatting ────────────────────────────────────


def _page_key(url: str) -> str:
    """One key for the addresses of a page: http or https, www, ending slash, anchor."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url
    host = parts.netloc.lower().removeprefix("www.")
    # "#/guide" is another page of the same app, "#guide" a place in one page.
    route = parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    return f"{host}{parts.path.rstrip('/')}?{parts.query}#{route}"


def without_repeats(results: List[Dict]) -> List[Dict]:
    """Keep the first result of each page, so repeats do not use up the limit."""
    pages: Dict[str, Dict] = {}
    for number, result in enumerate(results):
        url = result.get("url")
        pages.setdefault(_page_key(url) if url else f"#{number}", result)
    return list(pages.values())


def interleave(by_provider: Dict[str, List[Dict]]) -> List[Dict]:
    """Round-robin merge so every enabled provider is represented."""
    queues = [list(results) for results in by_provider.values()]
    merged: List[Dict] = []
    i = 0
    while any(queues):
        queue = queues[i % len(queues)]
        if queue:
            merged.append(queue.pop(0))
        i += 1
    return merged


def format_results(query: str, results: List[Dict], by_provider: Dict[str, List[Dict]]) -> str:
    """Format search results into a string for the LLM."""
    lines = [f'Web search results for "{query}":\n']
    for i, r in enumerate(results, 1):
        source = f" ({r['provider']})" if r.get("provider") else ""
        lines.append(f"{i}. {r['title']}{source}\n   URL: {r['url']}\n   {r['snippet']}\n")
    return "\n".join(lines)

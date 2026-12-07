"""arXiv query construction and lazy, threaded API access."""

import asyncio
import re
from typing import Any, Dict, List

# ── arXiv: subject-based query construction ─────────────────────────
#
# Per the arXiv API user manual (info.arxiv.org/help/api/user-manual.html):
#
# - searches are FIELD-prefixed: ti / au / abs / cat / all …
# - the SUBJECT (category, e.g. cs.AI) is searched via ``cat:``
# - multiple terms are combined with AND / OR / ANDNOT
# - multi-word phrases must be double-quoted
# - a space in a search_query "extends the query to include multiple
#   fields" — a raw sentence after ``all:`` is NOT a sentence search
#
# So a whole-sentence query like "latest research on transformers" is
# translated into subject + keyword form instead of being forwarded.

# Filler words that carry no arXiv search value (query-language noise
# from the LLM, plus generic research-browsing words).
ARXIV_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "on",
        "in",
        "for",
        "to",
        "and",
        "or",
        "with",
        "about",
        "into",
        "from",
        "by",
        "at",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "do",
        "does",
        "did",
        "can",
        "could",
        "will",
        "would",
        "should",
        "may",
        "might",
        "must",
        "shall",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "that",
        "this",
        "these",
        "those",
        "there",
        "here",
        "i",
        "me",
        "my",
        "we",
        "our",
        "you",
        "your",
        "he",
        "she",
        "it",
        "they",
        "them",
        "their",
        "us",
        "find",
        "search",
        "look",
        "look up",
        "lookup",
        "get",
        "give",
        "show",
        "tell",
        "please",
        "want",
        "need",
        "like",
        "latest",
        "recent",
        "new",
        "newest",
        "current",
        "today",
        "now",
        "top",
        "best",
        "good",
        "popular",
        "famous",
        "paper",
        "papers",
        "article",
        "articles",
        "study",
        "studies",
        "research",
        "researcher",
        "researchers",
        "work",
        "works",
        "publication",
        "publications",
        "preprint",
        "preprints",
        "arxiv",
        "pdf",
        "using",
        "use",
        "used",
        "based",
        "regarding",
        "some",
        "any",
        "all",
        "more",
        "most",
        "much",
        "many",
        "few",
    }
)

# A single arXiv subject/category code, e.g. "cs.AI", "cond-mat",
# "quant-ph", "cond-mat.mes-hall", "stat.ML", "physics.app-ph".
ARXIV_SUBJECT_RE = re.compile(r"^[a-z]+(?:-[a-z]+)*(?:\.[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)?$")


def arxiv_keywords(query: str, limit: int = 5) -> List[str]:
    """Content keywords extracted from a natural-language query.

    Lowercased, deduplicated, stopword-stripped, capped at ``limit``.
    """
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-']*", query or "")
    seen: set = set()
    out: List[str] = []
    for word in words:
        lower = word.lower().strip("'-")
        if not lower or lower in ARXIV_STOPWORDS or lower in seen:
            continue
        seen.add(lower)
        out.append(lower)
        if len(out) >= limit:
            break
    return out


def build_arxiv_query(query: str, subject: str = "") -> str:
    """Translate a user/LLM query into a well-formed arXiv search_query.

    Rules (see the arXiv API user manual):

    1. If the query is already wrapped in double quotes → exact phrase:
       ``all:"…"`` (e.g. paper-title searches).
    2. Otherwise the content keywords (stopwords stripped) are ANDed
       as single-word fields: ``all:kw1 AND all:kw2 …``.
    3. A configured subject (category) is prepended as
       ``cat:subject AND (…)`` — a subject alone browses that category.

    Returns "" when there is nothing searchable (no keywords and no
    subject) — the caller surfaces a clear error in that case.
    """
    subject = (subject or "").strip()
    stripped = (query or "").strip()

    terms: List[str] = []
    if len(stripped) >= 2 and stripped.startswith('"') and stripped.endswith('"'):
        phrase = stripped[1:-1].strip()
        if phrase:
            terms = [f'all:"{phrase}"']
    else:
        terms = [f"all:{kw}" for kw in arxiv_keywords(stripped)]

    parts: List[str] = []
    if subject:
        parts.append(f"cat:{subject}")
    parts.extend(terms)
    return " AND ".join(parts)


def _arxiv_sort_criterion(sort_by: str):
    """Map a configured sort name onto the package's sort criterion."""
    import arxiv as arxiv_pkg

    if (sort_by or "").strip() == "submittedDate":
        return arxiv_pkg.SortCriterion.SubmittedDate
    return arxiv_pkg.SortCriterion.Relevance


def _run_arxiv_search(search_query: str, max_results: int, sort_by: str) -> List[Dict[str, Any]]:
    """Blocking arXiv API call through the ``arxiv`` package.

    Runs inside asyncio.to_thread — the package is requests-based and
    sync. The client enforces arXiv's terms of use (one request per
    three seconds) and retries transient failures.
    """
    import arxiv as arxiv_pkg

    n = max(1, int(max_results))
    search = arxiv_pkg.Search(
        query=search_query,
        max_results=n,
        sort_by=_arxiv_sort_criterion(sort_by),
    )
    # page_size = max_results → exactly one small request.
    client = arxiv_pkg.Client(page_size=n, delay_seconds=3.0, num_retries=2)

    results: List[Dict[str, Any]] = []
    for res in client.results(search):
        title = re.sub(r"\s+", " ", (res.title or "")).strip()
        summary = re.sub(r"\s+", " ", (res.summary or "")).strip()
        authors = ", ".join(a.name for a in (res.authors or [])[:3])
        published = ""
        if res.published and res.published.year > 1900:
            published = res.published.strftime("%Y-%m")
        snippet = summary
        if authors:
            snippet = f"{authors}. {snippet}"
        if published:
            snippet = f"[{published}] {snippet}"
        results.append(
            {
                "provider": "ArXiv",
                "title": title,
                # entry_id is the stable abs page (http://arxiv.org/abs/…)
                "url": res.entry_id,
                "snippet": snippet[:400],
                "pdf_url": res.pdf_url or "",
                "categories": list(res.categories or [])[:4],
            }
        )
    return results


async def search_arxiv(
    query: str,
    subject: str = "",
    max_results: int = 5,
    sort_by: str = "relevance",
) -> tuple:
    """Query arXiv (subject + keywords) via the ``arxiv`` package."""
    try:
        import arxiv as _arxiv_pkg  # noqa: F401 — availability probe
    except ImportError:
        raise RuntimeError(
            "The 'arxiv' Python package is not installed "
            "(pip install arxiv) — ArXiv provider disabled"
        )

    search_query = build_arxiv_query(query, subject)
    if not search_query:
        raise RuntimeError(
            "ArXiv search is subject-based — configure a subject (e.g. cs.AI) or provide keywords"
        )

    # Subject-only browse: relevance order is undefined for a bare
    # cat: query — newest-first is the sensible default.
    if subject and not arxiv_keywords(query) and (sort_by or "relevance") == "relevance":
        sort_by = "submittedDate"

    results = await asyncio.to_thread(_run_arxiv_search, search_query, max_results, sort_by)
    return ("arxiv", results)

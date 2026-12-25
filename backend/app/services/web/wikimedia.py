"""Wikipedia, and other sites with the same software (MediaWiki).

Wikipedia answers programs only when they say who they are.
"""

import re

from bs4 import BeautifulSoup, Tag
import httpx

# https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy
USER_AGENT = "RealOpen-AI/0.1 (https://github.com/realopen-ai/realopen-ai)"


async def identify(request: httpx.Request) -> None:
    """Request hook of httpx clients, also called after a redirect."""
    if request.url.host.endswith((".wikipedia.org", ".wikimedia.org")):
        request.headers["User-Agent"] = USER_AGENT


# Everything around the text: numbers of references, edit links, boxes with links.
_CLUTTER = (
    ".mw-editsection, .reference, .reflist, .references, .navbox, .navbox-styles, .sidebar, "
    ".ambox, .hatnote, .sistersitebox, .side-box, .authority-control, .metadata, .noprint, "
    ".mw-empty-elt, .toc, figure, .thumb, .gallery, img, audio, video, "
    "[style*='display:none'], [style*='display: none']"
)


def article(soup: BeautifulSoup) -> Tag | None:
    """The text of a MediaWiki page: introduction, facts, then the sections."""
    parts = soup.select("#mw-content-text .mw-parser-output")
    text = max(parts, key=lambda part: len(part.get_text()), default=None)
    if text is None or not text.find("p"):
        return None
    for math in text.select(".mwe-math-element"):
        source = math.find("math")
        formula = str(source.get("alttext") or "") if source else ""
        formula = re.sub(r"^\{\\displaystyle (.*)\}$", r"\1", formula.strip(), flags=re.DOTALL)
        math.replace_with(f"${formula}$" if formula else math.get_text(" ", strip=True))
    for node in text.select(_CLUTTER):
        node.decompose()
    for heading in text.select(".mw-heading"):
        heading.unwrap()
    for link in text.find_all("a"):
        # Nearly every word is a link to another article: the addresses would take
        # most of the space that the model has for the page.
        if "external" not in (link.get("class") or []):
            link.unwrap()
    facts, first_section = text.select_one("table.infobox"), text.find("h2")
    if facts and first_section:
        first_section.insert_before(facts.extract())
    return text

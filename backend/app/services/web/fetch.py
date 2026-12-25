"""Bounded web downloads and browser-free Markdown extraction."""

import asyncio
from dataclasses import dataclass
import logging
import re
from urllib.parse import unquote, urljoin, urlsplit
import zlib

from bs4 import BeautifulSoup, Tag
from bs4.dammit import EncodingDetector
import httpx
from markdownify import MarkdownConverter
import trafilatura

from app.services.documents.file_check import pdf_unpacks_too_large
from app.services.documents.pdf_text import pdf_pages
from app.services.web import wikimedia
from app.services.web.local_addresses import public_only

MAX_DOWNLOAD_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 25 * 1024 * 1024
# A person waits for the answer: long PDFs are better added as documents.
MAX_PDF_PAGES = 100
PLAIN_TYPES = {"text/plain", "text/markdown", "text/csv", "application/json"}
HTML_TYPES = {"text/html", "application/xhtml+xml"}
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FetchedPage:
    requested_url: str
    url: str
    title: str
    content: str
    extractor: str
    author: str = ""
    date: str = ""

    def render(self) -> str:
        lines = [f"# {' '.join(self.title.split())}", "", f"Source: {self.url}"]
        if self.requested_url != self.url:
            lines.append(f"Requested URL: {self.requested_url}")
        if self.author:
            lines.append(f"Author: {self.author}")
        if self.date:
            lines.append(f"Page date (metadata): {self.date}")
        lines.extend([f"Extraction: {self.extractor}", "", self.content])
        return "\n".join(lines)


_REQUESTED = re.compile(r"# [^\n]*\n\nSource: [^\n]+\nRequested URL: ([^\n]+)\n")


def requested_url(rendered: str) -> str | None:
    """The address asked for, when a page rendered by FetchedPage was redirected."""
    match = _REQUESTED.match(rendered)
    return match[1] if match else None


def _language(element: Tag) -> str:
    candidates = [element, element.find("code"), element.parent]
    for candidate in candidates:
        if not isinstance(candidate, Tag):
            continue
        for value in candidate.get("class", []):
            match = re.fullmatch(r"(?:language-|lang-|highlight-)([\w+.-]+)", value)
            if match:
                return match[1].lower()
    return ""


class _MarkdownConverter(MarkdownConverter):
    def convert_pre(self, el, text, parent_tags):
        # Read the literal code, not inline Markdown conversions of <code>/<a>.
        # Longer fences keep embedded triple backticks inside the code block.
        code = el.get_text().strip("\n")
        if not code.strip():
            return ""
        fence = "`" * max(
            3, max((len(m.group()) + 1 for m in re.finditer(r"`{3,}", code)), default=3)
        )
        return f"\n\n{fence}{_language(el)}\n{code}\n{fence}\n\n"


def _root(html: str, url: str) -> tuple[Tag, bool]:
    """The main part of a page, and whether it is known to be only the text."""
    soup = BeautifulSoup(html, "html.parser")
    wiki = wikimedia.article(soup)
    for node in soup.select(
        "script, style, noscript, nav, footer, aside, [hidden], [aria-hidden='true']"
    ):
        node.decompose()
    for form in soup.find_all("form"):
        # Some sites put the whole page in a form.
        if sum(len(p.get_text(strip=True)) for p in form.find_all("p")) > 200:
            form.unwrap()
        else:
            form.decompose()
    articles = soup.find_all("article")
    # Several articles are a list, such as the front page of a newspaper.
    article = articles[0] if len(articles) == 1 else None
    root = wiki or soup.select_one("main, [role='main']") or article or soup.body or soup
    for anchor in root.find_all("a", href=True):
        try:
            target = urljoin(url, anchor["href"])
            if urlsplit(target).scheme not in {"http", "https"}:
                raise ValueError("Unsupported link scheme")
        except ValueError:
            del anchor["href"]
        else:
            anchor["href"] = target
    return root, wiki is not None


def _lost_structure(root: Tag, markdown: str) -> bool:
    fenced = list(
        re.finditer(r"(?ms)^(`{3,}|~{3,})([^\n]*)\n(.*?)^\1[ \t]*(?:\n|$)", markdown)
    )
    for block in root.find_all("pre"):
        code = block.get_text().strip("\n")
        language = _language(block)
        if code.strip() and not any(
            code in match[3] and (not language or match[2].strip().lower() == language)
            for match in fenced
        ):
            return True
    tables = root.find_all("table")
    if tables and "|" not in markdown:
        return True
    for table in tables:
        for cell in table.find_all(["th", "td"]):
            text = cell.get_text(" ", strip=True)
            if text and text not in markdown.replace("\\|", "|"):
                return True
    return False


def extract(html: str, url: str, requested_url: str | None = None) -> FetchedPage:
    """Use Trafilatura first; recover absent content/structure with Markdownify."""
    root, is_text = _root(html, url)
    try:
        metadata = trafilatura.extract_metadata(html, default_url=url, extensive=False)
    except Exception:
        logger.debug("Web page metadata extraction failed", exc_info=True)
        metadata = None
    title = (
        (metadata.title if metadata else None)
        or (root.find("h1").get_text(" ", strip=True) if root.find("h1") else None)
        or urlsplit(url).hostname
        or "Web page"
    )
    content = ""
    try:
        if not is_text:
            content = trafilatura.extract(
                html,
                url=url,
                output_format="markdown",
                include_comments=False,
                include_links=True,
                include_tables=True,
                favor_recall=True,
            ) or ""
    except Exception:
        logger.debug("Trafilatura extraction failed; trying Markdownify", exc_info=True)
    extractor = "trafilatura"
    if not content.strip() or _lost_structure(root, content):
        content = (
            _MarkdownConverter(heading_style="ATX", bullets="-", wrap=False)
            .convert(str(root))
            .strip()
        )
        extractor = "markdownify"
    if not content.strip():
        raise ValueError(
            "The page contained no readable content. It may require JavaScript or authentication."
        )
    return FetchedPage(
        requested_url=requested_url or url,
        url=url,
        title=title,
        content=content,
        extractor=extractor,
        author=(metadata.author or "") if metadata else "",
        date=(metadata.date or "") if metadata else "",
    )


def _decode(body: bytes, content_type: str) -> str:
    """The text in the encoding named by the server, else by the page itself."""
    response = httpx.Response(200, content=body, headers={"content-type": content_type})
    if response.charset_encoding is None:
        declared = EncodingDetector.find_declared_encoding(body, is_html=True)
        for encoding in ("utf-8-sig", declared):
            try:
                return body.decode(encoding)
            except (LookupError, TypeError, UnicodeDecodeError):
                continue
    return response.text


def _pdf_page(body: bytes, url: str, requested_url: str) -> FetchedPage:
    if pdf_unpacks_too_large(body):
        raise ValueError("This PDF unpacks to an unusually large size, so it was not read.")
    try:
        pages = pdf_pages(body, MAX_PDF_PAGES + 1)
    except Exception as error:
        raise ValueError("This PDF could not be read.") from error
    parts = [
        f"## Page {number}\n\n{text}"
        for number, text in enumerate(pages[:MAX_PDF_PAGES], 1)
        if text.strip()
    ]
    if not parts:
        raise ValueError("This PDF holds only images. Upload it as a document to read it.")
    if len(pages) > MAX_PDF_PAGES:
        parts.append(f"[Only the first {MAX_PDF_PAGES} pages were read.]")
    title = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    title = " ".join(title.split()) or urlsplit(url).hostname or "PDF"
    return FetchedPage(requested_url, url, title, "\n\n".join(parts), "text")


def _unpacker(encoding: str):
    """Unpack a page piece by piece, each up to a given size.

    A page of a few hundred bytes can unpack to gigabytes, and httpx unpacks a
    piece in full before its size can be checked.
    """
    encoding = encoding.lower().strip()
    if encoding in ("", "identity"):
        return lambda data, most: data
    if encoding not in ("gzip", "x-gzip", "deflate"):
        raise ValueError("The page is compressed in a way that Web Fetch does not read.")
    stream = None

    def unpack(data, most):
        nonlocal stream
        if not data:
            return data
        if stream is None:
            # Some servers send "deflate" without its header.
            bare = encoding == "deflate" and data[:1] != b"\x1f" and data[0] & 0x0F != 8
            stream = zlib.decompressobj(-zlib.MAX_WBITS if bare else zlib.MAX_WBITS | 32)
        try:
            return stream.decompress(data, most)
        except zlib.error:
            raise ValueError("The page arrived damaged and could not be unpacked.") from None

    return unpack


async def fetch(url: str, timeout_s: int = 20) -> FetchedPage:
    async with asyncio.timeout(timeout_s):
        async with public_only(
            httpx.AsyncClient(
                timeout=timeout_s,
                follow_redirects=True,
                max_redirects=5,
                event_hooks={"request": [wikimedia.identify]},
            )
        ) as client:
            async with client.stream(
                "GET",
                url,
                headers={
                    "Accept-Encoding": "gzip, deflate",
                    "Accept": "text/html,application/xhtml+xml,text/plain,text/markdown,"
                    "application/pdf;q=0.9,application/json;q=0.9,text/csv;q=0.9"
                },
            ) as response:
                response.raise_for_status()
                kind = (
                    response.headers.get("content-type", "")
                    .split(";", 1)[0]
                    .lower()
                    .strip()
                )
                path = response.url.path.lower()
                is_pdf = kind == "application/pdf" or (
                    kind in {"application/octet-stream", "binary/octet-stream"}
                    and path.endswith(".pdf")
                )
                if kind and not is_pdf and kind not in PLAIN_TYPES | HTML_TYPES:
                    raise ValueError(
                        f"Unsupported page content type: {kind}. Web Fetch reads HTML, text and PDF; upload documents for document extraction."
                    )
                limit = MAX_PDF_BYTES if is_pdf else MAX_DOWNLOAD_BYTES
                unpack = _unpacker(response.headers.get("content-encoding", ""))
                chunks, size = [], 0
                async for packed in response.aiter_raw():
                    chunk = unpack(packed, limit - size + 1)
                    size += len(chunk)
                    if size > limit:
                        raise ValueError(
                            f"Page exceeds the {limit // 1024**2} MiB Web Fetch download limit."
                        )
                    chunks.append(chunk)
                body, final_url = b"".join(chunks), str(response.url)
        if is_pdf:
            return await asyncio.to_thread(_pdf_page, body, final_url, url)
        text = _decode(body, response.headers.get("content-type", ""))
        if kind in PLAIN_TYPES:
            if not text.strip():
                raise ValueError("The page contained no readable content.")
            return FetchedPage(
                url, final_url, urlsplit(final_url).hostname or "Web page", text, "text"
            )
        return await asyncio.to_thread(extract, text, final_url, url)

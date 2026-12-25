"""Browser-free extraction, bounded downloads, and lossless result paging."""

import gzip
import re
import tracemalloc
from unittest.mock import AsyncMock
import zlib

import fitz
import httpx
import pytest

from app.agent import service
from app.agent.base import ToolRegistry
from app.agent.tools.discovery import ReadToolResultTool
from app.agent.tools.web_fetch import WebFetchTool
from app.services.web import fetch as web_fetch
from test_agent_protocol import agent as agent_fixture, call, run


@pytest.fixture
def agent(monkeypatch):
    return agent_fixture.__wrapped__(monkeypatch)


def mock_http(monkeypatch, handler):
    def unread(request):
        """A response made from bytes counts as read; from the web, it is not."""
        response = handler(request)
        if response.is_stream_consumed:
            response = httpx.Response(
                response.status_code,
                headers=response.headers,
                stream=httpx.ByteStream(response.content),
            )
        return response

    original = httpx.AsyncClient
    monkeypatch.setattr(
        web_fetch.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(unread), **kw),
    )


def test_article_extraction_removes_boilerplate_and_preserves_metadata():
    paragraphs = "".join(
        f"<p>Research finding {i}: plants use sunlight and water to produce energy through photosynthesis. This process supports growth and ecosystems.</p>"
        for i in range(8)
    )
    html = f"""<html><head><title>Photosynthesis explained</title><meta name="author" content="A. Researcher"><meta property="article:published_time" content="2025-02-12"></head><body><nav>BUY NOW NAVIGATION</nav><article><h1>Photosynthesis explained</h1>{paragraphs}<a href="https://example.org/research">Read the study</a></article><footer>FOOTER ADVERTISING</footer></body></html>"""
    page = web_fetch.extract(html, "https://example.org/article")
    assert page.extractor == "trafilatura"
    assert "Research finding" in page.content
    assert "BUY NOW" not in page.content and "FOOTER ADVERTISING" not in page.content
    assert page.author == "A Researcher"
    assert page.date == "2025-02-12"
    assert page.url == "https://example.org/article"


def test_fallback_preserves_code_indentation_language_tables_and_relative_links(
    monkeypatch,
):
    monkeypatch.setattr(
        web_fetch.trafilatura, "extract", lambda *a, **k: "Use an array."
    )
    html = """<nav>Ignore navigation</nav><main><h1>Arrays</h1><h2>Example</h2><pre><code class="language-python">if True:\n    print("hello")\n    # ``` inside code</code></pre><a href="../reference">Reference</a><table><tr><th>Name</th><th>Type</th></tr><tr><td>count</td><td>int</td></tr></table></main>"""
    page = web_fetch.extract(html, "https://example.org/docs/arrays")
    assert page.extractor == "markdownify"
    assert (
        '````python\nif True:\n    print("hello")\n    # ``` inside code\n````'
        in page.content
    )
    assert "## Example" in page.content
    assert "[Reference](https://example.org/reference)" in page.content
    assert "| Name | Type |" in page.content and "| count | int |" in page.content
    assert "Ignore navigation" not in page.content


@pytest.mark.parametrize("primary", [None, "", "   "])
def test_empty_primary_uses_markdownify(monkeypatch, primary):
    monkeypatch.setattr(web_fetch.trafilatura, "extract", lambda *a, **k: primary)
    page = web_fetch.extract(
        "<main><h1>Guide</h1><p>Bonjour مرحباً 🙂</p></main>", "https://example.org"
    )
    assert page.extractor == "markdownify"
    assert "Bonjour مرحباً 🙂" in page.content


def test_primary_error_falls_back_and_malformed_links_do_not_break_page(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("parser failed")

    monkeypatch.setattr(web_fetch.trafilatura, "extract", broken)
    page = web_fetch.extract(
        '<main><h1>Guide</h1><p>Useful text.</p><a href="http://[broken">Bad link</a><a href="javascript:alert(1)">Other link</a></main>',
        "https://example.org",
    )
    assert page.extractor == "markdownify"
    assert "Bad link" in page.content and "javascript:" not in page.content


def test_empty_script_only_page_fails_instead_of_becoming_evidence():
    with pytest.raises(ValueError, match="no readable content"):
        web_fetch.extract("<script>renderApp()</script>", "https://example.org")


def test_code_in_prose_does_not_count_as_preserved_code_block(monkeypatch):
    monkeypatch.setattr(
        web_fetch.trafilatura,
        "extract",
        lambda *a, **k: "Run print(42).\n\n```\nunrelated example\n```\n",
    )
    page = web_fetch.extract("<main><pre>print(42)</pre></main>", "https://example.org")
    assert page.extractor == "markdownify"
    assert "```\nprint(42)\n```" in page.content


@pytest.mark.asyncio
async def test_redirect_metadata_and_text_encoding(monkeypatch):
    def response(request):
        if request.url.path == "/old":
            return httpx.Response(302, headers={"Location": "/guide"})
        return httpx.Response(
            200,
            headers={"content-type": "text/plain; charset=utf-8"},
            content="Bonjour مرحباً 🙂".encode(),
        )

    mock_http(monkeypatch, response)
    page = await web_fetch.fetch("https://example.org/old")
    assert page.url == "https://example.org/guide"
    assert page.content == "Bonjour مرحباً 🙂"
    assert "Requested URL: https://example.org/old" in page.render()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["image/png", "application/octet-stream"])
async def test_binary_content_is_not_parsed_as_html(monkeypatch, kind):
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(
            200, headers={"content-type": kind}, content=b"binary"
        ),
    )
    result = await WebFetchTool().execute(url="https://example.org/file")
    assert not result.success and result.failure_kind == "execution"
    assert "Unsupported page content type" in result.output


@pytest.mark.asyncio
async def test_download_limit_applies_to_streamed_body(monkeypatch):
    monkeypatch.setattr(web_fetch, "MAX_DOWNLOAD_BYTES", 10)
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(
            200, headers={"content-type": "text/html"}, content=b"a" * 11
        ),
    )
    with pytest.raises(ValueError, match="download limit"):
        await web_fetch.fetch("https://example.org")


@pytest.mark.asyncio
async def test_operational_errors_are_tool_failures(monkeypatch):
    async def timeout(*args):
        raise TimeoutError()

    monkeypatch.setattr(web_fetch, "fetch", timeout)
    result = await WebFetchTool().execute(url="https://example.org")
    assert not result.success and result.tool_call.status == "error"
    assert "TimeoutError" in result.output


@pytest.mark.asyncio
async def test_extraction_runs_off_event_loop(monkeypatch):
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(
            200, headers={"content-type": "text/html"}, text="<main>Text</main>"
        ),
    )
    calls = []

    async def to_thread(fn, *args):
        calls.append(fn)
        return fn(*args)

    monkeypatch.setattr(web_fetch.asyncio, "to_thread", to_thread)
    await web_fetch.fetch("https://example.org")
    assert calls == [web_fetch.extract]


@pytest.mark.asyncio
async def test_agent_retains_full_page_and_pages_omitted_middle(agent, monkeypatch):
    tool = WebFetchTool()
    registry = ToolRegistry()
    registry.register(tool)
    registry.register(ReadToolResultTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {tool.name})
    monkeypatch.setattr(service.settings, "AGENT_TOOL_RESULT_MAX_CHARS", 6000)
    monkeypatch.setattr(
        "app.agent.tools.web_fetch._configured_limits", lambda: (20, 2000)
    )
    page = web_fetch.FetchedPage(
        "https://example.org",
        "https://example.org",
        "Long document",
        "Beginning. " * 800 + "MIDDLE_MARKER\n" + "End. " * 1500,
        "trafilatura",
    )
    raw = page.render()
    monkeypatch.setattr(web_fetch, "fetch", AsyncMock(return_value=page))
    captures = []

    async def stream(model, messages, **kwargs):
        captures.append(messages)
        if len(captures) == 1:
            yield {
                "tool_calls": [call({"url": page.url}, name=tool.name)],
                "done": True,
            }
        elif len(captures) == 2:
            joined = "\n".join(m.get("content", "") for m in messages)
            assert "MIDDLE_MARKER" not in joined
            ref = re.search(r'"result_ref"\s*:\s*"([^"]+)"', joined).group(1)
            yield {
                "tool_calls": [
                    call(
                        {
                            "result_ref": ref,
                            "offset": raw.index("MIDDLE_MARKER"),
                            "limit": 100,
                        },
                        name="read_tool_result",
                        id="read",
                    )
                ],
                "done": True,
            }
        else:
            assert any(
                "MIDDLE_MARKER" in m.get("content", "")
                for m in messages
                if m.get("role") == "tool"
            )
            yield {"content": "Read the omitted section.", "done": True}

    monkeypatch.setattr(service.providers, "stream_chat", stream)
    events = await run(
        messages=[{"role": "user", "content": "Read https://example.org"}]
    )
    assert len(captures) == 3
    assert any(event.get("tool_call", {}).get("output") == raw for event in events)


def respond(monkeypatch, body, kind):
    mock_http(
        monkeypatch,
        lambda _: httpx.Response(200, headers={"content-type": kind}, content=body),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["windows-1256", "utf-8"])
async def test_the_encoding_named_in_the_page_is_used(monkeypatch, encoding):
    text = "أعلنت الحكومة عن خطة جديدة للمدارس. " * 5
    html = f"<head><meta charset='{encoding}'></head><body><p>{text}</p></body>"
    respond(monkeypatch, html.encode(encoding), "text/html")
    page = await web_fetch.fetch("https://example.org")
    assert "أعلنت الحكومة عن خطة جديدة" in page.content


@pytest.mark.asyncio
async def test_a_wrong_encoding_name_does_not_break_the_page(monkeypatch):
    html = "<head><meta charset='unknown-1'></head><body><p>L'été à Fès</p></body>"
    respond(monkeypatch, html.encode(), "text/html")
    assert "L'été à Fès" in (await web_fetch.fetch("https://example.org")).content


def test_a_list_of_articles_and_a_page_in_a_form_are_read_whole(monkeypatch):
    monkeypatch.setattr(web_fetch.trafilatura, "extract", lambda *a, **k: "")
    news = "".join(f"<article><h2>News {n}</h2></article>" for n in range(3))
    page = web_fetch.extract(f"<body>{news}</body>", "https://example.org")
    assert all(f"News {n}" in page.content for n in range(3))
    text = "The ticket costs 40 dirhams. " * 10
    html = f"<form><h1>Prices</h1><p>{text}</p></form><form><p>Your email</p></form>"
    page = web_fetch.extract(html, "https://example.org")
    assert "# Prices" in page.content and "40 dirhams" in page.content
    assert "Your email" not in page.content


def pdf(*pages):
    with fitz.open() as document:
        for text in pages:
            document.new_page().insert_text((60, 80), text)
        return document.tobytes()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["application/pdf", "application/octet-stream"])
async def test_a_pdf_is_read_with_its_pages(monkeypatch, kind):
    respond(monkeypatch, pdf("Rent is 950 euros", "", "Two months"), kind)
    result = await WebFetchTool().execute(url="https://example.org/my%20lease.pdf")
    assert result.success, result.output
    assert result.output.startswith("# my lease.pdf\n\nSource: https://example.org/")
    assert "## Page 1\n\nRent is 950 euros\n\n## Page 3\n\nTwo months" in result.output


@pytest.mark.asyncio
async def test_pdfs_that_cannot_be_read_whole_say_so(monkeypatch):
    monkeypatch.setattr(web_fetch, "MAX_PDF_PAGES", 2)
    respond(monkeypatch, pdf("One", "Two", "Three"), "application/pdf")
    page = await web_fetch.fetch("https://example.org/a.pdf")
    assert "Three" not in page.content
    assert page.content.endswith("[Only the first 2 pages were read.]")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body,message", [(pdf(""), "only images"), (b"%PDF-broken", "could not be read")]
)
async def test_a_pdf_without_text_is_an_explained_failure(monkeypatch, body, message):
    respond(monkeypatch, body, "application/pdf")
    result = await WebFetchTool().execute(url="https://example.org/a.pdf")
    assert not result.success and message in result.output


@pytest.mark.asyncio
async def test_json_is_shown_as_it_is(monkeypatch):
    respond(monkeypatch, b'{"rate": 10.8}', "application/json")
    assert (await web_fetch.fetch("https://example.org/r")).content == '{"rate": 10.8}'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url,named",
    [
        ("https://en.wikipedia.org/wiki/Casablanca", True),
        ("https://ar.m.wikipedia.org/wiki/Casablanca", True),
        ("https://example.org/", False),
        ("https://wikipedia.org.example.org/", False),
    ],
)
async def test_the_app_names_itself_only_to_wikipedia(monkeypatch, url, named):
    seen = []

    def answer(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, headers={"content-type": "text/plain"}, text="Text")

    mock_http(monkeypatch, answer)
    await web_fetch.fetch(url)
    assert (seen == [web_fetch.wikimedia.USER_AGENT]) is named


def test_a_wiki_page_starts_with_its_introduction():
    languages = "".join(
        f'<li><a href="https://{n}.wikipedia.org/wiki/X" title="X">Language {n}</a></li>'
        for n in range(300)
    )
    html = f"""<html><head><title>Atlas - Wikipedia</title></head><body><main>
    <h1>Atlas</h1><ul>{languages}</ul><div id="mw-content-text">
    <div class="mw-parser-output"><p>Notice</p></div>
    <div class="mw-parser-output"><div class="hatnote">For other uses, see elsewhere.</div>
    <table class="infobox"><tr><th>Height</th><td>4,167 m</td></tr></table>
    <figure><img src="//upload/x.jpg"><figcaption>A photo</figcaption></figure>
    <p><b>Atlas</b> is a <a href="https://en.wikipedia.org/wiki/Mountain">mountain range</a>.<sup
    class="reference"><a href="#cite-1">[1]</a></sup></p>
    <div class="mw-heading"><h2>Height</h2><span class="mw-editsection">[edit]</span></div>
    <p>It follows <span class="mwe-math-element"><span style="display: none"><math
    alttext="{{\\displaystyle h=x^{{2}}}}"><mi>h</mi></math></span><img alt="h"></span>.
    See <a class="external text" href="https://peaks.example/">the survey</a>.</p>
    <table><tr><th>Peak</th><th>Metres</th></tr><tr><td>Toubkal</td><td>4167</td></tr></table>
    <div class="reflist"><ol><li>A book</li></ol></div>
    <div class="navbox">Mountains of the world</div></div></div></main></body></html>"""
    page = web_fetch.extract(html, "https://en.wikipedia.org/wiki/Atlas")
    text = page.content
    assert text.startswith("**Atlas** is a mountain range.\n")
    order = [text.index(part) for part in ("mountain range", "4,167 m", "## Height", "Toubkal")]
    assert order == sorted(order)
    assert "$h=x^{2}$" in text and "[the survey](https://peaks.example/)" in text
    for clutter in ("Language 7", "[1]", "[edit]", "A photo", "A book", "Mountains of", "other uses"):
        assert clutter not in text


def packed_page(monkeypatch, encoding, *pieces):
    async def body():
        for piece in pieces:
            yield piece

    def answer(request):
        assert request.headers["accept-encoding"] == "gzip, deflate"
        headers = {"content-type": "text/html", "content-encoding": encoding}
        return httpx.Response(200, headers=headers, content=body())

    mock_http(monkeypatch, answer)
    return web_fetch.fetch("https://example.com/page")


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["gzip", "x-gzip", "deflate", "bare deflate"])
async def test_a_packed_page_is_read(monkeypatch, encoding):
    page = b"<article><h1>Rent</h1><p>The rent is due on the first of the month.</p></article>"
    if encoding == "bare deflate":
        packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
        data = packer.compress(page) + packer.flush()
    else:
        data = gzip.compress(page) if "gzip" in encoding else zlib.compress(page)
    pieces = [data[:1], b"", data[1:9], data[9:]]
    result = await packed_page(monkeypatch, encoding.split()[-1], *pieces)
    assert "due on the first of the month" in result.content


@pytest.mark.asyncio
async def test_a_small_page_that_unpacks_to_a_huge_one_is_refused_early(monkeypatch):
    """The limit was only checked after everything was in memory."""
    data = gzip.compress(b"a" * 60 * 1024**2)
    assert len(data) < 65536
    tracemalloc.start()
    try:
        with pytest.raises(ValueError, match="5 MiB"):
            await packed_page(monkeypatch, "gzip", data)
        assert tracemalloc.get_traced_memory()[1] < 25 * 1024**2
    finally:
        tracemalloc.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "encoding,data,message",
    [("br", b"anything", "does not read"), ("gzip", b"not packed", "damaged")],
)
async def test_a_page_that_cannot_be_unpacked_says_so(monkeypatch, encoding, data, message):
    with pytest.raises(ValueError, match=message):
        await packed_page(monkeypatch, encoding, data)


@pytest.mark.asyncio
async def test_a_small_pdf_that_unpacks_to_a_huge_one_is_not_read(monkeypatch):
    packed = zlib.compress(b"(a) Tj " * 2_000_000, 9)
    body = b"%PDF-1.4\n4 0 obj\n<</Filter/FlateDecode>>stream\n" + packed + b"\nendstream"
    respond(monkeypatch, body, "application/pdf")
    with pytest.raises(ValueError, match="unusually large"):
        await web_fetch.fetch("https://example.com/report.pdf")

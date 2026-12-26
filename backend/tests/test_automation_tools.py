from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.agent import service
from app.agent.base import ToolCall, ToolResult
from app.agent.tools.pptx_gen import PptxGenTool
from app.agent.tools.web_fetch import WebFetchTool
from app.agent.tools.web_search import WebSearchTool
from app.services.automations import worker
from app.services.chat.blocks import BlockBuilder
from test_agent_protocol import agent as agent_fixture
from test_agent_protocol import call, script

agent = agent_fixture


@pytest.mark.asyncio
async def test_automation_can_search_then_generate_a_presentation(agent, monkeypatch):
    search = WebSearchTool()
    slides = PptxGenTool()
    for tool in (search, slides):
        registry = service.get_tool_registry()
        registry.register(tool)
    monkeypatch.setattr(service.config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(slides, "get_dynamic_description", AsyncMock(return_value="Slides"))
    search_result = ToolCall(
        id="search",
        name=search.name,
        type=search.tool_type,
        status="completed",
    )
    query = AsyncMock(
        return_value=ToolResult(True, "Source: https://example.com/source", search_result)
    )
    monkeypatch.setattr(search, "execute", query)
    pptx_result = ToolCall(
        id="slides",
        name=slides.name,
        type=slides.tool_type,
        status="completed",
        gen_results=[
            {
                "type": "presentation",
                "format": "pptx",
                "filename": "brief.pptx",
                "download_url": "/api/reports/sample/download",
                "artifact_id": str(uuid4()),
            }
        ],
    )
    generate = AsyncMock(return_value=ToolResult(True, "Presentation generated.", pptx_result))
    monkeypatch.setattr(slides, "execute", generate)
    captured = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"query": "new research"}, name=search.name, id="one")],
                    "done": True,
                }
            ],
            [
                {
                    "tool_calls": [
                        call(
                            {"topic": "Research brief", "outline": "https://example.com/source"},
                            name=slides.name,
                            id="two",
                        )
                    ],
                    "done": True,
                }
            ],
            [{"content": "I saved the research as a PowerPoint.", "done": True}],
        ],
    )

    run = SimpleNamespace(
        id=uuid4(),
        prompt="Research new findings and compile them into slides.",
        project_id=None,
        notify_new_findings=False,
    )
    builder = BlockBuilder()
    chunks = [chunk async for chunk in worker.generate(run, "qwen3:4b", uuid4(), builder)]
    assert any("brief.pptx" in chunk for chunk in chunks)
    query.assert_awaited_once()
    generate.assert_awaited_once()
    assert generate.await_args.kwargs["outline"] == "https://example.com/source"
    assert [item["filename"] for item in builder.deliverables] == ["brief.pptx"]
    assert "PowerPoint" in builder.get_text_content()
    assert agent.executed == []
    system_prompt = captured[0]["messages"][0]["content"]
    assert "You are executing the current check" in system_prompt
    assert "official listing pages" in system_prompt
    assert "evidence from a previous run" in system_prompt
    names = {tool["function"]["name"] for tool in captured[0]["tools"]}
    assert {search.name, slides.name} <= names
    assert "echo" not in names


@pytest.mark.asyncio
async def test_automation_chat_is_announced_and_replays_live_events(monkeypatch):
    import asyncio
    from contextlib import aclosing

    from app.services.automations.events import subscribe
    from app.services.chat.streams import get_stream, start_stream

    run = SimpleNamespace(
        id=uuid4(), prompt="Write a brief", project_id=None, notify_new_findings=False
    )
    conversation_id = uuid4()
    release = asyncio.Event()

    async def agent(*args, **kwargs):
        yield 'data: {"event":"message","message":{"content":"Live text"}}\n\n'
        yield 'data: {"event":"generation_done","generationDuration":1}\n\n'
        await release.wait()
        yield 'data: {"event":"done"}\n\n'

    monkeypatch.setattr(worker, "run_agent_stream", agent)
    monkeypatch.setattr(
        worker.model_prefs, "resolve_chat_request_model", AsyncMock(return_value="test")
    )
    monkeypatch.setattr(worker, "start_result_chat", AsyncMock(return_value=conversation_id))
    finish = AsyncMock(return_value=None)
    monkeypatch.setattr(worker, "finish", finish)

    async with aclosing(subscribe()) as events:
        assert await anext(events) == "data: {}\n\n"
        task = asyncio.create_task(worker.execute(run))
        try:
            assert await asyncio.wait_for(anext(events), 1) == "data: {}\n\n"
            stream = get_stream(str(conversation_id))
            assert stream is not None

            async def replacement():
                yield "data: [DONE]\n\n"

            with pytest.raises(ValueError):
                await start_stream(str(conversation_id), replacement())
            async with aclosing(stream.subscribe()) as live:
                chunk = await asyncio.wait_for(anext(live), 1)
                assert chunk.startswith("id: 1\n") and "Live text" in chunk
                assert stream.persisted_through == 0
                assert not finish.called
                release.set()
                tail = [item async for item in live]
            assert any("generation_done" in item for item in tail)
            assert tail[-1].endswith("data: [DONE]\n\n")
            assert stream.persisted_through == 2
            finish.assert_awaited_once()
            assert finish.await_args.args[1].get_text_content() == "Live text"
        finally:
            release.set()
            await task


def test_monitoring_requires_a_successful_fetch_for_each_reported_listing():
    from app.services.automations.findings import verify_findings

    builder = BlockBuilder()
    builder.on_tool_call_start({"id": "fetch", "type": "webfetch", "status": "running"})
    builder.on_tool_call_update(
        "fetch",
        {"status": "completed", "query": "https://jobs.example.com/opening?id=7&utm_source=feed"},
    )
    builder.on_message_token(
        'Here is the report.\n```json\n{"findings":[{"title":"Junior engineer",'
        '"url":"https://jobs.example.com/opening?id=7#apply","summary":"Paris"}]}\n```'
    )
    assert [finding.url for finding in verify_findings(builder)[0]] == [
        "https://jobs.example.com/opening?id=7"
    ]
    builder.replace_text(builder.get_text_content().replace("id=7", "id=8"))
    with pytest.raises(ValueError, match="not fetched"):
        verify_findings(builder)


def test_empty_monitoring_report_requires_completed_research():
    from app.services.automations.findings import verify_findings

    builder = BlockBuilder()
    builder.on_tool_call_start({"id": "search", "type": "websearch", "status": "running"})
    builder.on_message_token('{"findings":[]}')
    with pytest.raises(ValueError, match="No successful web research"):
        verify_findings(builder)
    builder.on_tool_call_update("search", {"status": "completed"})
    assert verify_findings(builder) == ([], [])


@pytest.mark.parametrize("cited", ["http://example.com/job/7", "https://www.example.com/jobs/7"])
def test_a_finding_may_name_the_address_before_or_after_a_redirect(cited):
    from app.services.automations.findings import verify_findings
    from app.services.web.fetch import FetchedPage

    page = FetchedPage(
        "http://example.com/job/7",
        "https://www.example.com/jobs/7",
        "Junior\n\nengineer",
        "Requested URL: https://evil.example.com/",
        "text",
    )
    builder = BlockBuilder()
    builder.on_tool_call_start({"id": "fetch", "type": "webfetch", "status": "running"})
    builder.on_tool_call_update(
        "fetch", {"status": "completed", "query": page.url, "output": page.render()}
    )
    report = '{"findings":[{"title":"Job","url":"%s","summary":"Paris"}]}'
    builder.on_message_token(report % cited)
    # Always the same address, so that the next check knows this page.
    assert [finding.url for finding in verify_findings(builder)[0]] == [page.url]
    builder.replace_text(report % "https://evil.example.com/")
    with pytest.raises(ValueError, match="not fetched"):
        verify_findings(builder)


def fetched_page(url):
    return ToolResult(
        True,
        "Page text",
        ToolCall(
            id="fetch", name="webfetch", type=WebFetchTool.tool_type, status="completed", query=url
        ),
    )


async def monitoring_run(monkeypatch, report):
    """A whole run in new-findings mode, with a scripted model and web page."""
    fetch = WebFetchTool()
    service.get_tool_registry().register(fetch)
    monkeypatch.setattr(service.config_store, "get_all_tool_configs", lambda: {})
    page = "https://jobs.example.com/7"
    monkeypatch.setattr(fetch, "execute", AsyncMock(return_value=fetched_page(page)))
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call({"url": page}, name=fetch.name, id="one")], "done": True}],
            [{"content": report, "done": True}],
        ],
    )
    monkeypatch.setattr(worker, "async_session_factory", MagicMock())
    known = [{"title": "Older job", "url": "https://jobs.example.com/1"}]
    monkeypatch.setattr(worker, "recent_findings", AsyncMock(return_value=known))
    finish = AsyncMock(return_value="The result")
    monkeypatch.setattr(worker, "finish", finish)
    run = SimpleNamespace(
        id=uuid4(),
        automation_id=uuid4(),
        prompt="Find junior jobs",
        project_id=None,
        notify_new_findings=True,
    )
    events = [
        event async for event in worker.result_events(run, "qwen3:4b", uuid4(), BlockBuilder())
    ]
    return captured, finish.await_args, events


@pytest.mark.asyncio
async def test_a_monitoring_run_keeps_the_verified_findings(agent, monkeypatch):
    report = (
        '```json\n{"findings":['
        '{"title":"Junior engineer","url":"https://jobs.example.com/7","summary":"Paris"},'
        '{"title":"Never opened","url":"https://jobs.example.com/8","summary":"Lyon"}]}\n```'
    )
    captured, finished, events = await monitoring_run(monkeypatch, report)
    system = captured[0]["messages"][0]["content"]
    assert '{"findings":[{"title":' in system
    assert "Older job" in str(captured[0]["messages"])
    assert finished.args[2] is None  # no error
    assert [finding.title for finding in finished.kwargs["findings"]] == ["Junior engineer"]
    assert finished.kwargs["left_out"] == ["Never opened"]
    assert any("The result" in event for event in events)
    # The report is for the app; the chat shows only the result.
    assert not any("Never opened" in event for event in events)


@pytest.mark.asyncio
async def test_a_monitoring_run_without_any_verified_finding_fails(agent, monkeypatch):
    report = '{"findings":[{"title":"Guess","url":"https://jobs.example.com/8","summary":"x"}]}'
    _, finished, _ = await monitoring_run(monkeypatch, report)
    assert finished.args[2] == "verification_failed"


def test_an_unusable_address_leaves_out_only_its_finding():
    from app.services.automations.findings import verify_findings

    builder = BlockBuilder()
    builder.on_tool_call_start({"id": "fetch", "type": "webfetch", "status": "running"})
    builder.on_tool_call_update("fetch", {"status": "completed", "query": "https://a.example/1"})
    builder.on_message_token(
        '{"findings":[{"title":"One","url":"https://a.example/1","summary":"x"},'
        '{"title":"Two","url":"not an address","summary":"x"}]}'
    )
    found, left_out = verify_findings(builder)
    assert [finding.title for finding in found] == ["One"]
    assert left_out == ["Two"]


def test_the_result_uses_the_language_of_the_app():
    from app.services.automations.findings import _TEXTS, Finding, render_new_findings

    one = Finding(title="Poste *junior*", url="https://a.example/1", summary="Paris")
    text = render_new_findings([one], ["[Autre]"], "fr")
    assert r"- **Poste \*junior\*** — Paris [Source officielle](https://a.example/1)" in text
    assert text.endswith("lors de cette vérification :\n\n- \\[Autre\\]")
    assert render_new_findings([], (), "ar") == _TEXTS["ar"]["none"]
    assert render_new_findings([], (), "xx") == "No new verified matches in this check."
    assert {frozenset(texts) for texts in _TEXTS.values()} == {frozenset(_TEXTS["en"])}

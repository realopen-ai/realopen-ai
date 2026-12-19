from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.agent import service
from app.agent.base import ToolCall, ToolResult
from app.agent.tools.pptx_gen import PptxGenTool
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
        id=uuid4(), prompt="Write a brief", project_id=None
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
    finish = AsyncMock()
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

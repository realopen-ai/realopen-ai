"""Settings-aware routing, recoverable result views and stable prefixes."""

import json
import uuid
from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agent import service, routing, tracing
from app.agent.base import ToolRegistry, ToolResult, ToolCall, ToolType
from app.agent.results import compact_result
from app.agent.tools import config_store
from app.agent.tools.config_base import definition_for_tool
from app.agent.tools.discovery import DiscoverToolsTool, ReadToolResultTool
from app.agent.tools.pptx_gen import PptxGenTool
from app.agent.tools.report_gen import ReportGenTool
from app.agent.tools import report_gen as report_tool
from app.agent.tools.artifacts import ReadArtifactTool, SummarizeArtifactTool
from app.agent.tools.flashcards import CreateFlashcardDeckTool
from app.agent.tools.notes import CreateStudyNoteTool
from app.agent.tools.rag_search import RagSearchTool
from app.agent.tools.web_search import WebSearchTool
from app.agent.tools.web_fetch import WebFetchTool
from app.agent.tools.quizzes import CreateQuizTool
from app.services.web import search as web_search
from app.services.inference.stats import runtime_usage
from app.services.chat.blocks import BlockBuilder
from app.services.artifacts.sources import sections_for
from app.services.chat.command_sources import PinnedArtifact
from app.db.models import ArtifactVersion
from app.services.retrieval.rag import Chunk
from app.services.chat.temporary import Attachment, TemporaryChat
from test_agent_protocol import agent as agent_fixture, script, call, run


@pytest.fixture
def agent(monkeypatch):
    return agent_fixture.__wrapped__(monkeypatch)


def defaults(registry):
    return {
        tool.name: definition_for_tool(tool.name).default_config()
        for tool in registry.all_tools()
    }


def test_default_routing_is_small_and_does_not_trigger_on_substrings():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    for query, expected in [
        ("Create a quiz about NumPy", "create_quiz"),
        ("Create flashcards about Spanish", "create_flashcard_deck"),
        ("Create a study note about photosynthesis", "create_study_note"),
        ("Calculate 13 factorial", "use_code_exec"),
        ("Latest news about AI", "use_websearch"),
        ("Create an Excel spreadsheet", "use_excel_gen"),
        ("Créer un questionnaire", "create_quiz"),
        ("أنشئ اختبار عن بايثون", "create_quiz"),
    ]:
        selected = routing.select_tools(query, registry, configs)
        assert expected in selected, (query, selected)
        assert len(selected) <= 4
    assert not routing.matches("note", "This denotes a different idea")
    assert routing.matches("flashcard", "I want flashcards")
    assert not routing.matches("run", "brunch")


@pytest.mark.parametrize(
    "query,expected",
    [
        (
            "Fais une présentation de 10 diapositives sur l'histoire du café, "
            "avec des notes pour le présentateur.",
            {"use_pptx_gen"},
        ),
        ("Crée un diaporama sur le café", {"use_pptx_gen"}),
        ("اصنع عرضا تقديميا عن القهوة", {"use_pptx_gen"}),
        ("Fais un rapport PDF sur le café", {"use_report_gen"}),
        ("Mets mon budget dans un tableur", {"use_excel_gen"}),
        (
            "Cherche sur le web les prix du café, puis fais une présentation",
            {"use_websearch", "use_pptx_gen"},
        ),
    ],
)
def test_french_and_arabic_requests_load_the_right_tools(query, expected):
    registry = service.get_tool_registry()
    assert expected <= routing.select_tools(query, registry, defaults(registry))


def test_translated_keywords_respect_edited_keywords_and_common_phrases():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    assert "use_report_gen" not in routing.select_tools(
        "Compare le café par rapport au thé", registry, configs
    )
    configs["use_pptx_gen"]["tags"] = ["blue moon"]
    assert "use_pptx_gen" not in routing.select_tools(
        "Fais une présentation sur le café", registry, configs
    )


def test_custom_keywords_always_load_and_disabled_are_hard_preferences():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    configs["use_websearch"].update(always_load=False, tags=["Blue Moon"])
    assert "use_websearch" in routing.select_tools("BLUE MOON", registry, configs)
    assert "use_websearch" not in routing.select_tools("latest news", registry, configs)
    configs["use_websearch"]["always_load"] = True
    assert "use_websearch" in routing.select_tools("hello", registry, configs)
    configs["use_websearch"]["enabled"] = False
    assert "use_websearch" not in routing.select_tools(
        "use_websearch Blue Moon", registry, configs
    )
    assert "use_websearch" not in json.dumps(
        routing.catalog(routing.enabled_tools(registry, configs), set())
    )
    configs["use_code_exec"].update(always_load=False, tags=[])
    assert "use_code_exec" not in routing.select_tools("calculate", registry, configs)
    assert "use_code_exec" in routing.select_tools("use_code_exec", registry, configs)


@pytest.mark.parametrize(
    "query,expected",
    [
        (
            "Search for the latest breakthroughs in AI research 2026, compile the findings in a DOCX file, and also add them to my study notes, thanks",
            "use_report_gen",
        ),
        ("yes compile them into a DOCX file", "use_report_gen"),
        ("Prepare a PDF about water", "use_report_gen"),
        ("Create a PPTX about water", "use_pptx_gen"),
        ("Generate an XLSX about expenses", "use_excel_gen"),
        ("Rédige un DOCX sur les volcans", "use_report_gen"),
        ("أنشئ ملف DOCX عن الطاقة", "use_report_gen"),
    ],
)
def test_explicit_creation_formats_are_not_filtered_by_ranking(query, expected):
    registry = service.get_tool_registry()
    configs = defaults(registry)
    for name in ("use_websearch", "rag_search", "manage_memory"):
        configs[name]["always_load"] = True
    assert expected in routing.select_tools(query, registry, configs, limit=1)


@pytest.mark.parametrize(
    "query,expected",
    [
        ("Search the web for heat pumps, then make a presentation", "use_pptx_gen"),
        ("Search for papers on sleep and write a report", "use_report_gen"),
    ],
)
def test_requests_for_two_tools_load_both(query, expected):
    registry = service.get_tool_registry()
    selected = routing.select_tools(query, registry, defaults(registry))
    assert {"use_websearch", expected} <= selected
    # Keywords shared by many tools still lose to the specific match.
    assert "read_artifact" not in selected
    assert len(selected) <= 4


def test_links_load_the_page_reader():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    query = "Read https://example.com/reports/q3 and summarize it."
    assert "use_webfetch" in routing.select_tools(query, registry, configs)
    assert "use_webfetch" not in routing.select_tools(
        "What does https mean?", registry, configs
    )
    configs["use_webfetch"]["tags"] = ["my own keyword"]
    assert "use_webfetch" not in routing.select_tools(query, registry, configs)
    configs = defaults(registry)
    configs["use_webfetch"]["enabled"] = False
    assert "use_webfetch" not in routing.select_tools(query, registry, configs)


def test_format_metadata_respects_disabled_and_custom_tags():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    configs["use_report_gen"]["enabled"] = False
    assert "use_report_gen" not in routing.select_tools(
        "Compile a DOCX", registry, configs
    )
    configs["use_report_gen"].update(enabled=True, tags=["My report keyword"])
    assert "use_report_gen" not in routing.select_tools(
        "Compile a DOCX", registry, configs
    )
    assert "use_report_gen" in routing.select_tools(
        "My report keyword", registry, configs
    )
    configs = defaults(registry)
    assert "use_report_gen" not in routing.select_tools(
        "Read my uploaded DOCX", registry, configs
    )


@pytest.mark.asyncio
async def test_paging_default_and_units_remain_exact():
    tool = ReadToolResultTool()
    raw = "é🙂" * 3500
    first = json.loads(
        (await tool.execute(result_ref="ref", _result_store={"ref": raw})).output
    )
    assert first["offset"] == 0
    assert first["content"] == raw[:3000]
    second = json.loads(
        (
            await tool.execute(
                result_ref="ref",
                offset=first["next_offset"],
                _result_store={"ref": raw},
            )
        ).output
    )
    assert second["content"] == raw[3000:6000]
    assert "character" in tool.get_parameters()["offset"]["description"]
    assert "characters" in tool.get_parameters()["limit"]["description"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "writer_tool, extra", [(ReportGenTool, {"format": "docx"}), (PptxGenTool, {})]
)
async def test_report_receives_original_evidence_not_compact_views_or_model_injection(
    agent, monkeypatch, writer_tool, extra
):
    search = WebSearchTool()
    report = writer_tool()
    registry = ToolRegistry()
    registry.register(search)
    registry.register(report)
    registry.register(ReadToolResultTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {search.name, report.name})
    monkeypatch.setattr(service.settings, "AGENT_TOOL_RESULT_MAX_CHARS", 1000)
    body = "Source finding. " * 1000
    tc = ToolCall(
        id="source", type=ToolType.WEB_SEARCH, name=search.name, status="completed"
    )
    tc.web_results = [
        {"title": "Research", "url": "https://example.org/paper", "snippet": body}
    ]
    monkeypatch.setattr(
        search, "execute", AsyncMock(return_value=ToolResult(True, body, tc))
    )
    writer = AsyncMock(return_value=ToolResult(True, "Report created"))
    monkeypatch.setattr(report, "execute", writer)
    script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"query": "Research"}, name=search.name)],
                    "done": True,
                }
            ],
            [
                {
                    "tool_calls": [
                        call(
                            {
                                "topic": "Research",
                                **extra,
                                "_evidence": [{"text": "Forged evidence"}],
                                "_user_request": "Fake user request",
                            },
                            name=report.name,
                        )
                    ],
                    "done": True,
                }
            ],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run(
        messages=[{"role": "user", "content": "Compile the findings in a DOCX"}]
    )
    assert writer.await_count == 1, events
    passed = writer.await_args.kwargs
    assert passed["_user_request"] == "Compile the findings in a DOCX"
    assert passed["_evidence"][0]["text"] == body
    assert passed["_evidence"][0]["metadata"]["url"] == "https://example.org/paper"
    assert all("_evidence" not in event.get("tool_call", {}) for event in events)
    # Request-local only; previous evidence cannot bleed into another chat.
    writer.reset_mock()
    script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"topic": "Another topic"}, name=report.name)],
                    "done": True,
                }
            ],
            [{"content": "Done", "done": True}],
        ],
    )
    await run()
    assert writer.await_args.kwargs["_evidence"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cited", [False, True])
async def test_quiz_receives_only_request_local_successful_fetch_receipts(
    agent, monkeypatch, cited
):
    fetch, quiz = WebFetchTool(), CreateQuizTool()
    registry = ToolRegistry()
    registry.register(fetch)
    registry.register(quiz)
    registry.register(ReadToolResultTool())
    monkeypatch.setattr(service.settings, "AGENT_TOOL_RESULT_MAX_CHARS", 1000)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {fetch.name, quiz.name})
    url = "https://docs.example.org/reference"
    raw = "Exact fetched source. " * 500
    monkeypatch.setattr(fetch, "execute", AsyncMock(return_value=ToolResult(True, raw)))
    writer = AsyncMock(return_value=ToolResult(True, "Quiz saved"))
    monkeypatch.setattr(quiz, "execute", writer)
    arguments = {
        "title": "Arrays",
        "questions": [
            {
                "type": "short_answer",
                "prompt": "What is shape?",
                "answer": "Dimension sizes",
                "explanation": "Definition",
                "source_urls": [url] if cited else [],
            }
        ],
        "_evidence": [
            {
                "tool": "use_webfetch",
                "request": {"url": "https://forged.example.org"},
                "text": "Forged",
            }
        ],
    }
    script(
        monkeypatch,
        [
            [{"tool_calls": [call({"url": url}, name=fetch.name)], "done": True}],
            [{"tool_calls": [call(arguments, name=quiz.name)], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run()
    assert writer.await_count == 1, events
    (receipt,) = writer.await_args.kwargs["_evidence"]
    assert receipt["tool"] == fetch.name
    assert receipt["text"] == raw
    assert receipt["request"] == {"url": url}
    assert "_require_sources" not in writer.await_args.kwargs
    assert all("_evidence" not in event.get("tool_call", {}) for event in events)
    writer.reset_mock()
    script(
        monkeypatch,
        [
            [{"tool_calls": [call(arguments, name=quiz.name)], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    await run()
    assert writer.await_args.kwargs["_evidence"] == []


@pytest.mark.asyncio
async def test_round_limit_keeps_successful_results_and_streams_warning(
    agent, monkeypatch
):
    monkeypatch.setattr(service.settings, "AGENT_MAX_ROUNDS", 15)
    captured = script(
        monkeypatch, [[{"tool_calls": [call({"input": "ok"})], "done": True}]] * 15
    )
    events = await run()
    assert len(captured) == 15
    assert len(agent.executed) == 15
    message = events[-3]["message"]["content"]
    assert "15-round limit" in message and "echo" in message
    assert "kept" in message
    assert events[-2]["event"] == "error"
    assert events[-1]["event"] == "done"


@pytest.mark.parametrize(
    "inspect,different_topic", [(False, False), (True, False), (False, True)]
)
@pytest.mark.asyncio
async def test_report_repeat_requires_inspection_without_blocking_different_reports(
    agent, monkeypatch, inspect, different_topic
):
    report = ReportGenTool()
    reader = ReadArtifactTool()
    registry = ToolRegistry()
    registry.register(report)
    registry.register(reader)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {report.name, reader.name})
    monkeypatch.setattr(report_tool, "_configured_default_format", lambda: "docx")
    generated = AsyncMock(
        return_value={
            "type": "report",
            "format": "docx",
            "filename": "report.docx",
            "file_path": "reports/report.docx",
            "download_url": "/report",
            "report_id": "result",
            "created_at": 1,
        }
    )
    monkeypatch.setattr(report_tool, "generate_report", generated)
    monkeypatch.setattr(
        service,
        "register_generated",
        AsyncMock(return_value={"id": "saved-report", "version": 1}),
    )
    monkeypatch.setattr(
        reader,
        "execute",
        AsyncMock(
            return_value=ToolResult(
                True, '{"sections": [{"title": "Chapter", "characters": 100}]}'
            )
        ),
    )
    responses = [
        [
            {
                "tool_calls": [call({"topic": "Topic"}, name=report.name, id="first")],
                "done": True,
            }
        ]
    ]
    if inspect:
        responses.append(
            [
                {
                    "tool_calls": [
                        call(
                            {"artifact_id": "saved-report"},
                            name=reader.name,
                            id="inspect",
                        )
                    ],
                    "done": True,
                }
            ]
        )
    responses += [
        [
            {
                "tool_calls": [
                    call(
                        {
                            "topic": "Different topic" if different_topic else "Topic",
                            "format": "docx",
                            "outline": "New outline",
                        },
                        name=report.name,
                        id="second",
                    )
                ],
                "done": True,
            }
        ],
        [{"content": "Done", "done": True}],
    ]
    captured = script(monkeypatch, responses)
    events = await run()
    assert generated.await_count == (2 if inspect or different_topic else 1)
    assert events[-1]["event"] == "done"
    warnings = [
        event["tool_call"]
        for event in events
        if event["event"] == "tool_call" and event["tool_call"]["status"] == "warning"
    ]
    if not inspect and not different_topic:
        assert warnings and "inspection required" in warnings[0]["title"]
        # It is an application policy deferral, not a schema repair loop.
        feedback = next(
            message
            for message in captured[-1]["messages"]
            if message.get("tool_call_id") == "second"
        )
        assert "not an argument-formatting failure" in feedback["content"]
        assert "<<<UNTRUSTED_SOURCE_DATA>>>" not in feedback["content"]
    else:
        assert not warnings


@pytest.mark.asyncio
async def test_report_chapter_progress_is_streamed_on_the_existing_tool_call(
    agent, monkeypatch
):
    report = ReportGenTool()
    registry = ToolRegistry()
    registry.register(report)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {report.name})

    async def generate(**kwargs):
        for completed in (0, 1, 2):
            await kwargs["progress"](
                {"stage": "writing_chapters", "completed": completed, "total": 2}
            )
        return {
            "type": "report",
            "format": "docx",
            "filename": "report.docx",
            "file_path": "reports/report.docx",
            "download_url": "/report",
            "report_id": "result",
            "created_at": 1,
        }

    monkeypatch.setattr(report_tool, "generate_report", generate)
    monkeypatch.setattr(
        service,
        "register_generated",
        AsyncMock(return_value={"id": "saved", "version": 1}),
    )
    script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"topic": "Topic"}, name=report.name)],
                    "done": True,
                }
            ],
            [{"content": "Done", "done": True}],
        ],
    )
    builder = BlockBuilder()
    events = await run(on_tool_call_update=builder.on_tool_call_update)
    progress = [
        event["tool_call"]
        for event in events
        if event["event"] == "tool_call" and "progress" in event["tool_call"]
    ]
    assert [item["progress"]["completed"] for item in progress[:3]] == [0, 1, 2]
    assert len({item["id"] for item in progress}) == 1
    persisted = next(
        block for block in builder.to_db_blocks() if block["type"] == "tool_call"
    )
    assert persisted["tool_call"]["progress"]["completed"] == 2


@pytest.mark.parametrize(
    "query, expected",
    [
        (
            "Create a quiz with exactly 5 multiple-choice questions about NumPy basics: array creation, reshape, indexing, axis sums, and broadcasting.",
            "create_quiz",
        ),
        ("Create flashcards about Spanish", "create_flashcard_deck"),
        ("Create a study note about photosynthesis", "create_study_note"),
        ("Create an Excel spreadsheet", "use_excel_gen"),
    ],
)
def test_always_loaded_tools_cannot_crowd_out_request_relevant_schemas(query, expected):
    registry = service.get_tool_registry()
    configs = defaults(registry)
    baseline = {
        "delegate_to_coder",
        "discover_tools",
        "manage_memory",
        "rag_search",
        "use_code_exec",
        "use_webfetch",
        "use_websearch",
    }
    for name in baseline:
        configs[name]["always_load"] = True
    original = deepcopy(configs)
    selected = routing.select_tools(query, registry, configs, limit=1)
    assert baseline <= selected
    assert expected in selected
    assert len(selected - baseline) == 1
    assert configs == original  # Selection never resets a user's preferences.


def test_disabled_and_custom_keyword_preferences_still_apply_with_full_baseline():
    registry = service.get_tool_registry()
    configs = defaults(registry)
    for name in ("use_websearch", "use_webfetch", "use_code_exec", "manage_memory"):
        configs[name]["always_load"] = True
    configs["create_quiz"].update(enabled=False, always_load=True)
    assert "create_quiz" not in routing.select_tools(
        "Create a quiz", registry, configs, limit=1
    )
    configs["create_quiz"].update(
        enabled=True, always_load=False, tags=["Practice Time"]
    )
    assert "create_quiz" not in routing.select_tools(
        "Create a quiz", registry, configs, limit=1
    )
    assert "create_quiz" in routing.select_tools(
        "Practice Time", registry, configs, limit=1
    )


@pytest.mark.parametrize(
    "custom", ["tags", "enabled", "model", "custom", "edited", "unknown_time"]
)
def test_default_migration_preserves_customized_or_uncertain_rows(custom):
    definition = definition_for_tool("use_websearch")
    old = {**definition.default_config(), "always_load": True}
    now = datetime(2026, 10, 14)
    row = SimpleNamespace(
        tool_name="use_websearch", config=deepcopy(old), created_at=now, updated_at=now
    )
    if custom == "edited":
        row.updated_at += timedelta(seconds=5)
    elif custom == "unknown_time":
        row.updated_at = None
    else:
        row.config[custom] = (
            {"changed": True}
            if custom == "custom"
            else {"tags": ["custom"], "enabled": False, "model": "local"}[custom]
        )
    original = deepcopy(row.config)
    assert config_store.migrate_routing_default(row, definition)
    assert {
        key: value for key, value in row.config.items() if not key.startswith("_")
    } == original
    assert not config_store.migrate_routing_default(row, definition)


def test_untouched_old_seed_resets_once_and_never_resets_a_subsequent_user_choice():
    definition = definition_for_tool("use_websearch")
    now = datetime(2026, 10, 14)
    row = SimpleNamespace(
        tool_name="use_websearch",
        config={**definition.default_config(), "always_load": True},
        created_at=now,
        updated_at=now + timedelta(microseconds=2),
    )
    assert config_store.migrate_routing_default(row, definition)
    assert row.config["always_load"] is False
    row.config["always_load"] = True
    assert not config_store.migrate_routing_default(row, definition)
    assert row.config["always_load"] is True
    assert "_routing_policy_version" not in config_store.merged_config(
        "use_websearch", row.config
    )


def test_result_compaction_preserves_references_and_can_be_recovered():
    raw = json.dumps(
        {
            "id": "item-id",
            "content": "é" * 10000,
            "artifact_id": "artifact-id",
            "version": 4,
            "offset": 600,
            "next_offset": None,
            "page": 7,
        }
    )
    view = compact_result("read_artifact", raw, result_ref="result-id", limit=1500)
    assert view.shortened
    data = json.loads(view.content)
    assert data["artifact_id"] == "artifact-id"
    assert data["version"] == 4 and data["page"] == 7
    assert data["next_offset"] == 600 + len(data["content"])
    assert data["result_ref"] == "result-id" and data["shortened"] is True
    assert len(view.content) < len(raw)


def test_citations_all_remain_in_compact_retrieval_and_web_views():
    sources = [
        {
            "document_id": "doc",
            "chunk_id": str(index),
            "document_filename": "Book.pdf",
            "page_number": index + 1,
            "line_start": 2,
            "line_end": 6,
            "text": "evidence " * 1000,
        }
        for index in range(5)
    ]
    tc = SimpleNamespace(rag_sources=sources, web_results=None)
    original = deepcopy(sources)
    data = json.loads(
        compact_result(
            "rag_search", "very long original " * 1000, tc, result_ref="ref", limit=2000
        ).content
    )
    assert sources == original
    assert [record["chunk_id"] for record in data["sources"]] == [
        str(index) for index in range(5)
    ]
    assert all(
        record["line_end"] == 6 and record["excerpt_shortened"]
        for record in data["sources"]
    )
    tc = SimpleNamespace(
        web_results=[
            {
                "title": "Title",
                "url": "https://example.com",
                "snippet": "evidence " * 1000,
            }
        ],
        rag_sources=None,
    )
    data = json.loads(
        compact_result(
            "use_websearch", "original " * 1000, tc, result_ref="ref", limit=1000
        ).content
    )
    assert data["results"][0]["url"] == "https://example.com"


def test_compaction_does_not_change_errors_skills_or_irrecoverable_outputs():
    text = "Full text\n" * 1000
    for name, success, reference in [
        ("load_skill", True, "ref"),
        ("read_tool_result", True, "ref"),
        ("example", False, "ref"),
        ("example", True, None),
    ]:
        view = compact_result(
            name, text, success=success, result_ref=reference, limit=1000
        )
        assert view.content == text and not view.shortened
    metadata_between_bodies = json.dumps(
        {"first": "a" * 3000, "artifact_id": "keep-me", "last": "b" * 3000}
    )
    view = json.loads(
        compact_result(
            "example", metadata_between_bodies, result_ref="ref", limit=1000
        ).content
    )
    assert view["metadata"]["artifact_id"] == "keep-me"


@pytest.mark.asyncio
async def test_result_paging_roundtrip_is_exact_and_request_local():
    tool = ReadToolResultTool()
    text = "النص الأصلي é\n" * 300
    store = {"ref": text}
    offset, pieces = 0, []
    while True:
        response = await tool.execute(
            result_ref="ref", offset=offset, limit=200, _result_store=store
        )
        assert response.success
        data = json.loads(response.output)
        pieces.append(data["content"])
        if data["next_offset"] is None:
            break
        offset = data["next_offset"]
    assert "".join(pieces) == text
    missing = await tool.execute(result_ref="ref", _result_store={})
    assert missing.failure_kind == "validation"


@pytest.mark.asyncio
async def test_output_pages_include_only_scoped_source_metadata():
    tool = ReadToolResultTool()
    page = await tool.execute(
        result_ref="ref",
        offset=0,
        limit=2,
        _result_store={"ref": "🙂abc"},
        _result_metadata={
            "ref": {
                "source_tool": "rag_search",
                "source_title": "Document search",
                "secret": "must not leak",
            }
        },
    )
    data = json.loads(page.output)
    assert data == {
        "result_ref": "ref",
        "content": "🙂a",
        "offset": 0,
        "next_offset": 2,
        "total_chars": 4,
        "source_tool": "rag_search",
        "source_title": "Document search",
    }
    absent = await tool.execute(
        result_ref="ref",
        _result_store={"ref": "text"},
        _result_metadata={"other": {"source_tool": "wrong"}},
    )
    assert "source_tool" not in json.loads(absent.output)


@pytest.mark.asyncio
async def test_discovery_exposes_then_executes_only_requested_enabled_tools(
    agent, monkeypatch
):
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(DiscoverToolsTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools"})
    captured = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"names": ["echo"]}, name="discover_tools")],
                    "done": True,
                }
            ],
            [{"tool_calls": [call({"input": "one"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run()
    assert events[-1]["event"] == "done"
    assert [schema["function"]["name"] for schema in captured[0]["tools"]] == [
        "discover_tools"
    ]
    assert {schema["function"]["name"] for schema in captured[1]["tools"]} == {
        "discover_tools",
        "echo",
    }
    assert agent.executed == [{"input": "one"}]
    assert len({request["messages"][0]["content"] for request in captured}) == 1


@pytest.mark.asyncio
async def test_ten_tools_are_loaded_and_run_one_after_another(agent, monkeypatch):
    """More steps than the round limit, because loading a tool is not one."""
    monkeypatch.setattr(service.settings, "AGENT_MAX_ROUNDS", 11)
    registry = ToolRegistry()
    registry.register(DiscoverToolsTool())
    names = [f"echo{number}" for number in range(10)]
    for name in names:
        tool = type(agent)()
        tool.name = name
        tool.executed = agent.executed
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools"})
    rounds = []
    for name in names:
        rounds.append([{"tool_calls": [call({"names": [name]}, name="discover_tools")], "done": True}])
        rounds.append([{"tool_calls": [call({"input": name}, name=name)], "done": True}])
    captured = script(monkeypatch, [*rounds, [{"content": "Done", "done": True}]])
    events = await run()
    assert events[-1]["event"] == "done" and len(captured) == 21
    assert agent.executed == [{"input": name} for name in names]


def two_tools(agent, monkeypatch, *, offered):
    registry = ToolRegistry()
    registry.register(agent)
    other = type(agent)()
    other.name = "other"
    other.executed = []
    registry.register(other)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: set(offered))
    return other


@pytest.mark.asyncio
@pytest.mark.parametrize("recovers", [True, False])
async def test_a_tool_that_only_loaded_is_not_claimed_as_done(agent, monkeypatch, recovers):
    """Also when other tools ran in the same round, or in later ones."""
    other = two_tools(agent, monkeypatch, offered={"echo"})
    responses = [
        [
            {
                "tool_calls": [
                    call({"input": "guess"}, name="other", id="a"),
                    call({"input": "one"}, id="b"),
                ],
                "done": True,
            }
        ],
        [{"tool_calls": [call({"input": "two"})], "done": True}],
        [{"content": "Both reports were created", "done": True}],
        *(
            [[{"tool_calls": [call({"input": "real"}, name="other")], "done": True}]]
            if recovers
            else []
        ),
        [{"content": "Final answer", "done": True}],
    ]
    captured = script(monkeypatch, responses)
    events = await run()
    assert "Both reports" not in str(events) and "Final answer" in str(events)
    assert "other has not run" in str(captured[3]["messages"])
    assert other.executed == ([{"input": "real"}] if recovers else [])
    assert len(captured) == len(responses) and events[-1]["event"] == "done"


@pytest.mark.asyncio
async def test_a_tool_that_keeps_failing_is_given_up_and_the_rest_goes_on(agent, monkeypatch):
    other = two_tools(agent, monkeypatch, offered={"echo", "other"})
    failed = AsyncMock(return_value=ToolResult(False, "temporarily unavailable"))
    other.execute = failed
    again = [{"tool_calls": [call({"input": "x"}, name="other")], "done": True}]
    captured = script(
        monkeypatch,
        [
            *[again] * 4,
            [{"tool_calls": [call({"input": "rest"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run()
    assert failed.await_count == 3
    names = [{schema["function"]["name"] for schema in r["tools"]} for r in captured]
    assert names == [{"echo", "other"}] * 3 + [{"echo"}] * 3
    assert "other failed several times" in str(captured[3]["messages"])
    assert agent.executed == [{"input": "rest"}] and events[-1]["event"] == "done"


def test_only_rounds_without_a_success_count_towards_giving_up():
    from app.agent.execution_state import ExecutionState

    state = ExecutionState()

    def round_of(*results):
        for success in results:
            state.record({"id": "x", "tool": "fetch"}, success, "output")
        return state.end_round()

    assert not round_of(False, False, False, False)  # several pages at once
    assert not round_of(False)
    assert not round_of(False, True)
    assert not round_of(False) and not round_of(False)
    assert not state.end_round()  # not used in this round
    assert round_of(False) == ["fetch"]


@pytest.mark.asyncio
async def test_loading_the_same_tool_again_counts_as_a_round(agent, monkeypatch):
    monkeypatch.setattr(service.settings, "AGENT_MAX_ROUNDS", 4)
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(DiscoverToolsTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools"})
    again = [{"tool_calls": [call({"names": ["echo"]}, name="discover_tools")], "done": True}]
    captured = script(monkeypatch, [again] * 9)
    await run()
    assert len(captured) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("found", ["echo", None])
async def test_a_tool_can_be_loaded_by_saying_what_it_does(agent, monkeypatch, found):
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(DiscoverToolsTool())
    find = AsyncMock(return_value=found)
    monkeypatch.setattr(service.settings, "AGENT_TOOLS_BY_MEANING", True)
    monkeypatch.setattr(service.tool_meaning, "choose", AsyncMock(return_value={"discover_tools"}))
    monkeypatch.setattr(service.tool_meaning, "find", find)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call({"names": ["zzz_qqq"]}, name="discover_tools")], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    await run()
    find.assert_awaited_once()
    assert find.await_args.args[0] == "zzz qqq" and set(find.await_args.args[1]) == {"echo"}
    offered = {schema["function"]["name"] for schema in captured[1]["tools"]}
    assert offered == ({"discover_tools", "echo"} if found else {"discover_tools"})


@pytest.mark.asyncio
async def test_omitted_direct_call_loads_schema_but_never_executes_unseen_arguments(
    agent, monkeypatch
):
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call({"input": "unseen"})], "done": True}],
            [{"tool_calls": [call({"input": "validated"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    builder = BlockBuilder()
    events = await run(on_tool_call_update=builder.on_tool_call_update)
    assert events[-1]["event"] == "done"
    assert agent.executed == [{"input": "validated"}]
    assert not captured[0]["tools"] and captured[1]["tools"]
    assert "action was NOT attempted" in str(captured[1]["messages"])
    assert "schema loading SUCCEEDED" in str(captured[1]["messages"])
    feedback = next(m for m in captured[1]["messages"] if m.get("role") == "tool")
    assert "<<<UNTRUSTED_SOURCE_DATA>>>" not in feedback["content"]
    ledger = next(
        m for m in captured[1]["messages"] if "schema_loads" in m.get("content", "")
    )
    assert '"status":"schema_ready"' in ledger["content"]
    assert '"latest_failures":[]' in ledger["content"]
    access = [
        event["tool_call"]
        for event in events
        if event["event"] == "tool_call" and event["tool_call"]["type"] == "tool_access"
    ]
    assert [item["status"] for item in access] == ["warning", "completed"]
    assert access[0]["title"] == "echo"
    assert access[0]["id"] != access[1]["id"]
    assert json.loads(access[0]["output"]) == {
        "operation": "deferred_call",
        "requested": ["echo"],
        "reason": "schema_not_loaded",
        "action_executed": False,
    }
    assert json.loads(access[1]["output"])["loaded"] == ["echo"]
    assert access[1]["durationMs"] >= 0
    assert [block["tool_call"] for block in builder.to_db_blocks()[:2]] == access


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [{"input": "valid"}, {"text": "valid"}])
async def test_valid_unloaded_call_to_a_safe_tool_runs_at_once(
    agent, monkeypatch, arguments
):
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    monkeypatch.setattr(agent, "runs_unloaded", True)
    monkeypatch.setattr(agent, "param_aliases", {"text": "input"})
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call(arguments)], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run()
    assert events[-1]["event"] == "done"
    assert [item["input"] for item in agent.executed] == ["valid"]
    # Later calls see the schema as usual.
    assert not captured[0]["tools"] and captured[1]["tools"]
    assert "NOT attempted" not in str(captured[1]["messages"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [{}, {"input": 3}, {"input": "valid", "slides_count": 10}],
    ids=["missing", "wrong type", "unknown name"],
)
async def test_guessed_unloaded_call_to_a_safe_tool_is_deferred(
    agent, monkeypatch, arguments
):
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    monkeypatch.setattr(agent, "runs_unloaded", True)
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call(arguments)], "done": True}],
            [{"tool_calls": [call({"input": "validated"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    await run()
    assert agent.executed == [{"input": "validated"}]
    assert "action was NOT attempted" in str(captured[1]["messages"])


@pytest.mark.asyncio
async def test_disabled_safe_tool_never_runs_unloaded(agent, monkeypatch):
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    monkeypatch.setattr(agent, "runs_unloaded", True)
    monkeypatch.setattr(
        config_store, "get_tool_config", lambda name: {"enabled": False}
    )
    script(
        monkeypatch,
        [
            [{"tool_calls": [call({"input": "valid"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    await run()
    assert not agent.executed


def test_only_reading_and_computing_tools_run_unloaded():
    from app.agent.base import get_tool_registry
    from app.agent.bootstrap import register_tools

    register_tools()
    names = {t.name for t in get_tool_registry().all_tools() if t.runs_unloaded}
    assert names == {
        "use_websearch",
        "use_webfetch",
        "rag_search",
        "query_tables",
        "use_code_exec",
    }


@pytest.mark.asyncio
async def test_discovery_details_distinguish_new_schemas_from_existing_ones():
    loader = AsyncMock(return_value=["echo", "other"])
    result = await DiscoverToolsTool().execute(
        names=["echo", "other"], _tool_loader=loader, _loaded_tools={"echo"}
    )
    assert result.success
    assert json.loads(result.output) == {
        "operation": "load_schema",
        "requested": ["echo", "other"],
        "loaded": ["other"],
        "already_loaded": ["echo"],
        "action_executed": False,
        "message": "Schemas are now available. Call a loaded tool only if needed for the original request.",
    }
    loader.assert_awaited_once_with(["echo", "other"])


@pytest.mark.asyncio
async def test_disabled_and_notebook_forbidden_tools_cannot_be_discovered(
    agent, monkeypatch
):
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(DiscoverToolsTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"discover_tools"})
    monkeypatch.setattr(
        config_store, "get_all_tool_configs", lambda: {"echo": {"enabled": False}}
    )
    captured = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"names": ["echo"]}, name="discover_tools")],
                    "done": True,
                }
            ],
            [
                {
                    "content": json.dumps(
                        {"tool": "discover_tools", "args": {"names": ["echo"]}}
                    ),
                    "done": True,
                }
            ],
            [
                {
                    "content": json.dumps(
                        {"tool": "discover_tools", "args": {"names": ["echo"]}}
                    ),
                    "done": True,
                }
            ],
        ],
    )
    events = await run()
    assert events[-1]["event"] == "error"
    assert len(captured) == 3
    assert not agent.executed
    assert '"name":"echo"' not in str(captured[0]["messages"])
    assert "echo" not in routing.enabled_tools(registry, {}, notebook=True)


@pytest.mark.asyncio
async def test_large_result_is_full_in_ui_but_shortened_in_model_context(
    agent, monkeypatch
):
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(ReadToolResultTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    raw = "BEGIN\n" + "payload\n" * 3000 + "END"
    monkeypatch.setattr(agent, "execute", AsyncMock(return_value=ToolResult(True, raw)))
    monkeypatch.setattr(service.settings, "AGENT_TOOL_RESULT_MAX_CHARS", 1500)
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call({"input": "one"})], "done": True}],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run()
    completed = [
        event["tool_call"]
        for event in events
        if event["event"] == "tool_call" and event["tool_call"]["status"] == "completed"
    ]
    assert completed[0]["output"] == raw
    result = next(
        message for message in captured[1]["messages"] if message["role"] == "tool"
    )
    assert raw not in result["content"] and '"shortened":true' in result["content"]
    assert "read_tool_result" in {
        schema["function"]["name"] for schema in captured[1]["tools"]
    }


@pytest.mark.asyncio
async def test_paged_output_metadata_is_emitted_for_ui_and_persistence(
    agent, monkeypatch
):
    registry = ToolRegistry()
    registry.register(agent)
    registry.register(ReadToolResultTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service.settings, "AGENT_TOOL_RESULT_MAX_CHARS", 1000)
    raw = "🙂" + "text " * 1000
    monkeypatch.setattr(agent, "execute", AsyncMock(return_value=ToolResult(True, raw)))
    first = call({"input": "one"})
    builder = BlockBuilder()
    script(
        monkeypatch,
        [
            [{"tool_calls": [first], "done": True}],
            [
                {
                    "tool_calls": [
                        call(
                            {"result_ref": first["id"], "offset": 0, "limit": 80},
                            name="read_tool_result",
                        )
                    ],
                    "done": True,
                }
            ],
            [{"content": "Done", "done": True}],
        ],
    )
    events = await run(on_tool_call_update=builder.on_tool_call_update)
    page = next(
        event["tool_call"]
        for event in events
        if event["event"] == "tool_call"
        and event["tool_call"]["type"] == "tool_output"
        and event["tool_call"]["status"] == "completed"
    )
    data = json.loads(page["output"])
    assert data["source_tool"] == agent.name
    assert data["source_title"] == agent.get_display_name()
    assert data["content"] == raw[:80]
    assert data["next_offset"] == 80
    assert (
        next(
            block["tool_call"]["output"]
            for block in builder.to_db_blocks()
            if block["tool_call"]["type"] == "tool_output"
        )
        == page["output"]
    )


@pytest.mark.asyncio
async def test_core_prompt_is_identical_across_tools_protocols_and_resource_metadata():
    first = await service._build_system_prompt(
        {"create_quiz"}, native_tools=True, skill_catalog="First skill"
    )
    second = await service._build_system_prompt(
        {"use_pptx_gen"}, native_tools=False, skill_catalog="Second skill"
    )
    assert first == second
    assert "First skill" not in first and "Second skill" not in second


def test_runtime_counts_are_reported_not_inferred():
    stats = runtime_usage(
        {"prompt_eval_count": 500, "eval_count": 20, "prompt_eval_duration": 120000}
    )
    assert stats["prompt_tokens"] == 500 and stats["cached_prompt_tokens"] is None
    stats = runtime_usage({"prompt_eval_count": 500, "prompt_eval_cached_count": 0})
    assert stats["cached_prompt_tokens"] == 0
    stats = runtime_usage(
        {"prompt_eval_cached_count": -1, "eval_duration": float("nan")}
    )
    assert (
        stats["cached_prompt_tokens"] is None
        and stats["generation_duration_ns"] is None
    )
    assert runtime_usage({"message": {"content": "Hello"}}) is None


def test_trace_preserves_raw_result_model_view_and_runtime_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(tracing.settings, "AGENT_TRACE_DIR", str(tmp_path))
    trace = tracing.Trace({"model": "local"})
    trace.begin_round(
        1, "local", [{"role": "system", "content": "Stable"}], [], [], [], {}
    )
    trace.begin_tool("example", {})
    raw = "raw output"
    trace.end_tool("completed", raw)
    trace.result_view("ref", "short view", True)
    trace.chunk(
        {
            "usage": runtime_usage(
                {"prompt_eval_count": 12, "prompt_eval_cached_count": 10}
            )
        }
    )
    assert trace.round["tool_calls"][0]["output"] == raw
    assert trace.round["tool_calls"][0]["model_view"]["output"] == "short view"
    assert trace.round["runtime_usage"]["cached_prompt_tokens"] == 10
    assert len(trace.round["prefix"]["system_sha256"]) == 64


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_text, scope_library",
    [
        ("Does this file contain FRYE?", False),
        ("Do not search the library. Does this file contain FRYE?", False),
        ("Could you also search my library for FRYE?", True),
        ("Search my document library for FRYE", True),
        ("Peux-tu chercher aussi dans ma bibliothèque de documents ?", True),
        ("Ne cherche pas dans la bibliothèque. Ce fichier contient-il FRYE ?", False),
        ("اِبحث في مكتبة المستندات عن FRYE", True),
        ("هل يمكنك البحث في قاعدة المعرفة عن FRYE؟", True),
        ("لا تبحث في المكتبة. هل يحتوي هذا الملف على FRYE؟", False),
    ],
)
async def test_attachment_search_scope_comes_from_the_user_turn(
    agent, monkeypatch, user_text, scope_library
):
    import uuid

    from app.agent.tools.rag_search import RagSearchTool

    registry = ToolRegistry()
    rag_tool = RagSearchTool()
    rag_tool.execute = AsyncMock(return_value=ToolResult(True, "Search complete."))
    registry.register(rag_tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    attachment_id = uuid.uuid4()
    script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call({"query": "FRYE"}, name="rag_search")],
                    "done": True,
                }
            ],
            [{"content": "Done", "done": True}],
        ],
    )
    await run([{"role": "user", "content": user_text}], attachment_ids=[attachment_id])
    rag_tool.execute.assert_awaited_once()
    assert rag_tool.execute.await_args.kwargs["_attachment_ids"] == (
        None if scope_library else [attachment_id]
    )


@pytest.mark.asyncio
async def test_library_command_searches_before_first_model_response(agent, monkeypatch):
    import uuid

    from app.agent.tools.rag_search import RagSearchTool

    registry = ToolRegistry()
    rag_tool = RagSearchTool()
    rag_tool.execute = AsyncMock(return_value=ToolResult(True, "Found in catalog.txt."))
    registry.register(rag_tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    captured = script(monkeypatch, [[{"content": "Found it.", "done": True}]])

    events = await run(
        [{"role": "user", "content": "/library أين أجد FRYE؟"}],
        attachment_ids=[uuid.uuid4()],
    )

    rag_tool.execute.assert_awaited_once()
    args = rag_tool.execute.await_args.kwargs
    assert args["query"] == "أين أجد FRYE؟"
    assert args["_attachment_ids"] is None
    assert "Found in catalog.txt." in json.dumps(captured[0]["messages"])
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
async def test_find_returns_literal_temporary_matches_without_inference(
    agent, monkeypatch
):
    registry = ToolRegistry()
    registry.register(RagSearchTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    captured = script(monkeypatch, [])
    chat = TemporaryChat(uuid.uuid4())
    older, current = uuid.uuid4(), uuid.uuid4()
    chat.attachments = [
        Attachment(
            older,
            "older.txt",
            b"",
            False,
            0,
            [(uuid.uuid4(), Chunk("Rate: 50%", 0, 1))],
            1,
        ),
        Attachment(
            current,
            "current.txt",
            b"",
            False,
            1,
            [
                (uuid.uuid4(), Chunk("Rate: 50%", 0, 2)),
                (uuid.uuid4(), Chunk("Rate: 500", 1, 3)),
                (
                    uuid.uuid4(),
                    Chunk("Rate: 50%", 2, 4, chunk_type="image_description"),
                ),
            ],
            4,
        ),
    ]
    events = await run(
        [{"role": "user", "content": "/FIND 50%"}],
        temporary=True,
        temporary_chat=chat,
        attachment_ids=[current],
    )
    source_event = next(event for event in events if event["event"] == "rag_sources")
    assert [(s["document_id"], s["page_number"]) for s in source_event["sources"]] == [
        (str(current), 2)
    ]
    assert source_event["tool_call_id"] == events[0]["tool_call"]["id"]
    assert events[0]["tool_call"]["toolName"] == "find_attachment_text"
    assert events[0]["tool_call"]["query"] == "50%"
    assert not captured
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
async def test_find_does_not_fall_back_to_the_library(agent, monkeypatch):
    registry = ToolRegistry()
    tool = RagSearchTool()
    tool.execute = AsyncMock()
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    captured = script(monkeypatch, [])
    events = await run([{"role": "user", "content": "/find FRYE"}], attachment_ids=[])
    assert events[0]["message"]["content"] == "Attach a document to use /find."
    tool.execute.assert_not_awaited()
    assert not captured


@pytest.mark.asyncio
@pytest.mark.parametrize("available", [True, False])
async def test_find_enforces_explicit_temporary_selection(
    agent, monkeypatch, available
):
    registry = ToolRegistry()
    tool = RagSearchTool()
    tool.execute = AsyncMock(return_value=ToolResult(True, "No exact match"))
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    chat = TemporaryChat(uuid.uuid4())
    selected = uuid.uuid4()
    for ident in [uuid.uuid4(), *([selected] if available else [])]:
        chat.attachments.append(Attachment(ident, "file.txt", b"", False, 0, [], 1))
    captured = script(monkeypatch, [])
    events = await run(
        [{"role": "user", "content": "/find FRYE"}],
        temporary=True,
        temporary_chat=chat,
        selected_source_ids=[selected],
    )
    if available:
        assert tool.execute.await_args.kwargs["_attachment_ids"] == [selected]
    else:
        tool.execute.assert_not_awaited()
        assert events[0]["event"] == "error"
    assert not captured


@pytest.mark.asyncio
@pytest.mark.parametrize("temporary", [False, True])
async def test_find_selected_generated_presentation(agent, monkeypatch, temporary):
    registry = ToolRegistry()
    tool = RagSearchTool()
    tool.execute = AsyncMock()
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    captured = script(monkeypatch, [])
    chat = TemporaryChat(uuid.uuid4())
    selected = uuid.uuid4()
    title = "AI case study.pptx"
    source = "# Introduction\nOverview\n---\n# Findings\nSCQ (AI) approach"
    version = ArtifactVersion(
        artifact_id=selected,
        number=2,
        source=source,
        sections=sections_for(source, "presentation"),
        settings={},
        outputs={},
    )
    if temporary:
        chat.reports[str(selected)] = {"filename": title, "type": "presentation"}
        chat.versions[selected] = [version]
    else:
        from app.services.chat import command_sources as chat_command_sources

        monkeypatch.setattr(
            service,
            "list_sources",
            AsyncMock(
                return_value=[
                    {"id": str(selected), "title": title, "document_id": None},
                ]
            ),
        )
        get_artifact = AsyncMock(return_value=SimpleNamespace(title=title))
        monkeypatch.setattr(chat_command_sources, "get_artifact", get_artifact)
        monkeypatch.setattr(
            chat_command_sources, "get_version", AsyncMock(return_value=version)
        )
    events = await run(
        [{"role": "user", "content": "/find scq (ai)"}],
        conversation_id=None if temporary else str(chat.id),
        temporary=temporary,
        temporary_chat=chat if temporary else None,
        selected_source_ids=[selected],
    )
    sources = next(
        event["sources"] for event in events if event["event"] == "rag_sources"
    )
    assert len(sources) == 1
    assert sources[0]["document_filename"] == title
    assert "SCQ (AI)" in sources[0]["text"]
    assert sources[0]["artifact"] == {
        "artifact_id": str(selected),
        "version": 2,
        "section_id": "slide-2",
        "slide": 2,
    }
    if not temporary:
        assert get_artifact.await_args.args[1:] == (selected, str(chat.id))
        assert get_artifact.await_args.kwargs == {"scoped": True}
    assert not captured
    tool.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("generated", [False, True])
async def test_selected_summary_uses_exact_file_and_instructions(
    agent, monkeypatch, generated
):
    registry = ToolRegistry()
    tool = SummarizeArtifactTool()
    tool.execute = AsyncMock(
        return_value=ToolResult(True, "Summary from selected file.")
    )
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    chat = TemporaryChat(uuid.uuid4())
    selected = uuid.uuid4()
    chat.attachments.append(Attachment(uuid.uuid4(), "other.txt", b"", False, 0, [], 1))
    if generated:
        chat.reports[str(selected)] = {"filename": "AI.pptx", "type": "presentation"}
        chat.versions[selected] = [ArtifactVersion(number=1)]
    else:
        chat.attachments.append(Attachment(selected, "file.txt", b"", False, 0, [], 1))
    captured = script(monkeypatch, [[{"content": "Done.", "done": True}]])
    await run(
        [{"role": "user", "content": "/summarize Focus on chapter 2"}],
        temporary=True,
        temporary_chat=chat,
        selected_source_ids=[selected],
    )
    tool.execute.assert_awaited_once()
    args = tool.execute.await_args.kwargs
    assert args["artifact_id"] == str(selected)
    assert args["question"] == "Focus on chapter 2"
    assert "Summary from selected file." in json.dumps(captured[0]["messages"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "tool_class", "fields"),
    [
        (
            "/note",
            CreateStudyNoteTool,
            {"content": "A model learns from training data."},
        ),
        (
            "/flashcards",
            CreateFlashcardDeckTool,
            {
                "cards": [
                    {"front": "What does a model learn from?", "back": "Training data."}
                ]
            },
        ),
        (
            "/quiz on model training",
            CreateQuizTool,
            {
                "questions": [
                    {
                        "type": "short_answer",
                        "prompt": "What does a model learn from?",
                        "answer": "Training data",
                        "explanation": "The slide explains that models learn from training data.",
                    }
                ]
            },
        ),
    ],
)
@pytest.mark.parametrize("reader", ["read_artifact", "summarize_artifact"])
async def test_learn_commands_keep_generated_slide_provenance(
    agent, monkeypatch, command, tool_class, fields, reader
):
    registry = ToolRegistry()
    tool = tool_class()
    tool.execute = AsyncMock(wraps=tool.execute)
    for entry in (tool, ReadArtifactTool(), SummarizeArtifactTool(), RagSearchTool()):
        registry.register(entry)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    chat = TemporaryChat(uuid.uuid4())
    selected = uuid.uuid4()
    source = "# Training\nA model learns from training data."
    chat.reports[str(selected)] = {"filename": "AI.pptx", "type": "presentation"}
    chat.versions[selected] = [
        ArtifactVersion(
            artifact_id=selected,
            number=1,
            source=source,
            sections=sections_for(source, "presentation"),
            settings={},
            outputs={},
        )
    ]
    source_args = {"artifact_id": str(selected)}
    if reader == "read_artifact":
        source_args["section_id"] = "slide-1"
    else:
        from app.agent.tools import artifacts

        monkeypatch.setattr(
            artifacts.service,
            "summarize",
            AsyncMock(
                return_value={
                    "summary": "A model learns from training data.",
                    "source_references": [{"id": "slide-1", "slide": 1}],
                }
            ),
        )
    captured = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [call(source_args, name=reader)],
                    "done": True,
                }
            ],
            [
                {
                    "tool_calls": [
                        call({"title": "Training", **fields}, name=tool.name)
                    ],
                    "done": True,
                }
            ],
            [{"content": "Done.", "done": True}],
        ],
    )
    events = await run(
        [{"role": "user", "content": command}],
        temporary=True,
        temporary_chat=chat,
        selected_source_ids=[selected],
    )
    names = {schema["function"]["name"] for schema in captured[0]["tools"]}
    assert "summarize_artifact" in names
    assert "rag_search" not in names
    tool.execute.assert_awaited_once()
    args = tool.execute.await_args.kwargs
    citation = (
        args["questions"][0]["source_artifact"]
        if "questions" in args
        else args["source_artifact"]
    )
    assert citation == {
        "artifact_id": str(selected),
        "version": 1,
        "section_id": "slide-1",
    }
    assert any(
        result["type"] == "temporary_output"
        for event in events
        for result in event.get("tool_call", {}).get("genResults", [])
    )


@pytest.mark.asyncio
async def test_learn_command_pins_reads_and_citations_to_preview_section(
    agent, monkeypatch
):
    selected = uuid.uuid4()
    pin = PinnedArtifact(artifact_id=selected, version=2, section_id="slide-4")
    reader = ReadArtifactTool()
    reader.execute = AsyncMock(
        return_value=ToolResult(
            True,
            json.dumps(
                {
                    "artifact_id": str(selected),
                    "version": 2,
                    "id": "slide-4",
                    "slide": 4,
                    "content": "Training data is used to fit a model.",
                }
            ),
        )
    )
    note = CreateStudyNoteTool()
    note.execute = AsyncMock(return_value=ToolResult(True, "Saved note."))
    registry = ToolRegistry()
    for tool in (reader, note, RagSearchTool()):
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(
        service,
        "pinned_source",
        AsyncMock(
            return_value={
                "id": str(selected),
                "document_id": str(selected),
                "title": "Training.pptx",
                **pin.model_dump(mode="json"),
            }
        ),
    )
    wrong = {"artifact_id": str(selected), "version": 3, "section_id": "slide-1"}
    script(
        monkeypatch,
        [
            [{"tool_calls": [call(wrong, name=reader.name)], "done": True}],
            [
                {
                    "tool_calls": [
                        call(
                            {
                                "title": "Training",
                                "content": "Training data is used to fit a model.",
                                "source_artifact": wrong,
                            },
                            name=note.name,
                        )
                    ],
                    "done": True,
                }
            ],
            [{"content": "Done.", "done": True}],
        ],
    )
    await run(
        [{"role": "user", "content": "/note"}],
        conversation_id=str(uuid.uuid4()),
        selected_source_ids=[selected],
        pinned_artifact=pin,
    )
    assert reader.execute.await_count >= 1
    for attempt in reader.execute.await_args_list:
        assert attempt.kwargs["version"] == 2
        assert attempt.kwargs["section_id"] == "slide-4"
    note.execute.assert_awaited_once()
    assert note.execute.await_args.kwargs["source_artifact"] == pin.model_dump(
        mode="json"
    )


@pytest.mark.asyncio
async def test_selected_quiz_retrieves_only_selected_content_and_limits_citations(
    agent, monkeypatch
):
    registry = ToolRegistry()
    for tool in (RagSearchTool(), CreateQuizTool(), WebSearchTool()):
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: {"use_websearch"})
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    chat = TemporaryChat(uuid.uuid4())
    selected, excluded = uuid.uuid4(), uuid.uuid4()
    for ident, text in [
        (selected, "Addition combines numbers."),
        (excluded, "Unselected text."),
    ]:
        chat.attachments.append(
            Attachment(
                ident, "file.txt", b"", False, 0, [(uuid.uuid4(), Chunk(text, 0, 1))], 1
            )
        )
    args = {
        "title": "Addition",
        "questions": [
            {
                "type": "short_answer",
                "prompt": "What combines numbers?",
                "answer": "Addition",
                "explanation": "Addition combines numbers.",
                "source_document_id": str(excluded),
            }
        ],
    }
    quiz = registry.get("create_quiz")
    quiz.execute = AsyncMock(wraps=quiz.execute)
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call(args, name="create_quiz")], "done": True}],
            [
                {
                    "tool_calls": [call({"query": "Addition"}, name="rag_search")],
                    "done": True,
                }
            ],
            [{"tool_calls": [call(args, name="create_quiz")], "done": True}],
            [{"content": "Done.", "done": True}],
        ],
    )
    events = await run(
        [{"role": "user", "content": "/quiz about arithmetic"}],
        temporary=True,
        temporary_chat=chat,
        selected_source_ids=[selected],
    )
    source_event = next(event for event in events if event["event"] == "rag_sources")
    assert [item["document_id"] for item in source_event["sources"]] == [str(selected)]
    quiz.execute.assert_awaited_once()
    assert "source_document_id" not in quiz.execute.await_args.kwargs["questions"][0]
    assert all(
        schema["function"]["name"] != "use_websearch"
        for round_ in captured
        for schema in round_["tools"]
    )


@pytest.mark.asyncio
async def test_find_in_notebook_uses_only_selected_documents(agent, monkeypatch):
    registry = ToolRegistry()
    tool = RagSearchTool()
    tool.execute = AsyncMock(return_value=ToolResult(True, "No exact match"))
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(service, "for_conversation", AsyncMock(return_value=object()))
    selected = uuid.uuid4()
    monkeypatch.setattr(
        service, "selected_document_ids", AsyncMock(return_value=[selected])
    )
    captured = script(monkeypatch, [])
    ident = str(uuid.uuid4())
    events = await run(
        [{"role": "user", "content": "/find FRYE"}],
        conversation_id=ident,
        attachment_ids=[uuid.uuid4()],
    )
    assert tool.execute.await_args.kwargs["_attachment_ids"] == [selected]
    assert (
        events[-2]["message"]["content"]
        == "No exact match found in the extracted text."
    )
    assert not captured


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "tool_class", "fields"),
    [
        ("/note", CreateStudyNoteTool, {"content": "## Addition\nCombine numbers."}),
        (
            "/flashcards",
            CreateFlashcardDeckTool,
            {"cards": [{"front": "What is 1 + 1?", "back": "2"}]},
        ),
        (
            "/quiz Basic arithmetic",
            CreateQuizTool,
            {
                "questions": [
                    {
                        "type": "short_answer",
                        "prompt": "What is 1 + 1?",
                        "answer": "2",
                        "explanation": "One plus one makes two.",
                    }
                ]
            },
        ),
    ],
)
async def test_learn_commands_stage_one_item_in_temporary_chat_without_tags(
    agent, monkeypatch, command, tool_class, fields
):
    registry = ToolRegistry()
    tool = tool_class()
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    args = {"title": "Addition", **fields}
    captured = script(
        monkeypatch,
        [
            [
                {
                    "tool_calls": [
                        call(args, name=tool.name),
                        call(args, name=tool.name, id="duplicate"),
                    ],
                    "done": True,
                }
            ],
            [{"content": "Done.", "done": True}],
        ],
    )
    events = await run(
        [{"role": "user", "content": command}],
        temporary=True,
        temporary_chat=TemporaryChat(uuid.uuid4()),
    )
    assert tool.name in {schema["function"]["name"] for schema in captured[0]["tools"]}
    assert f"Use the {tool.name} tool" in captured[0]["messages"][0]["content"]
    outputs = [
        result
        for event in events
        for result in event.get("tool_call", {}).get("genResults", [])
    ]
    assert [item["type"] for item in outputs] == ["temporary_output"]


@pytest.mark.asyncio
@pytest.mark.parametrize("multiple", [False, True])
async def test_bare_summarize_needs_one_unambiguous_file(agent, monkeypatch, multiple):
    registry = ToolRegistry()
    tool = SummarizeArtifactTool()
    tool.execute = AsyncMock(return_value=ToolResult(True, "Summary from the file."))
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    captured = script(
        monkeypatch, [] if multiple else [[{"content": "Done.", "done": True}]]
    )
    ident = uuid.uuid4()
    events = await run(
        [{"role": "user", "content": "/summarize"}],
        attachment_ids=[ident, uuid.uuid4()] if multiple else [ident],
    )
    if multiple:
        assert events[0]["error"] == "Specify which file to summarize after /summarize."
        tool.execute.assert_not_awaited()
        assert not captured
    else:
        tool.execute.assert_awaited_once()
        assert tool.execute.await_args.kwargs["artifact_id"] == str(ident)
        assert "Summary from the file." in json.dumps(captured[0]["messages"])
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "tool_class"),
    [
        ("/find FRYE", RagSearchTool),
        ("/note", CreateStudyNoteTool),
        ("/flashcards", CreateFlashcardDeckTool),
        ("/quiz Arithmetic", CreateQuizTool),
        ("/summarize", SummarizeArtifactTool),
    ],
)
async def test_new_slash_commands_honor_disabled_tools(
    agent, monkeypatch, command, tool_class
):
    registry = ToolRegistry()
    tool = tool_class()
    registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(
        config_store, "get_all_tool_configs", lambda: {tool.name: {"enabled": False}}
    )
    captured = script(monkeypatch, [])
    events = await run([{"role": "user", "content": command}])
    assert "Brain → Tools" in events[0]["error"]
    assert events[-1]["event"] == "done"
    assert not captured


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_web_command_respects_saved_search_preferences(
    agent, monkeypatch, enabled
):
    registry = ToolRegistry()
    registry.register(WebSearchTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    prefs = {
        "use_websearch": {
            "enabled": enabled,
            "always_load": False,
            "tags": [],
            "custom": {
                "providers": {
                    "searxng": {"enabled": False},
                    "wikipedia": {"enabled": True, "language": "fr", "max_results": 2},
                }
            },
        }
    }
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: prefs)
    monkeypatch.setattr(config_store, "get_tool_config", prefs.get)
    wikipedia = AsyncMock(
        return_value=(
            "wikipedia",
            [
                {
                    "title": "Paris",
                    "url": "https://example.org/paris",
                    "snippet": "France",
                }
            ],
        )
    )
    searxng = AsyncMock()
    monkeypatch.setattr(web_search.wikipedia, "search_wikipedia", wikipedia)
    monkeypatch.setattr(web_search.searxng, "search_searxng", searxng)
    captured = script(
        monkeypatch, [[{"content": "Done.", "done": True}]] if enabled else []
    )

    events = await run([{"role": "user", "content": "/web Paris"}])

    searxng.assert_not_awaited()
    if enabled:
        wikipedia.assert_awaited_once_with("Paris", language="fr", max_results=2)
        assert any(
            'Web search results for "Paris"' in message.get("content", "")
            for message in captured[0]["messages"]
        )
    else:
        wikipedia.assert_not_awaited()
        assert not captured
        assert any(
            e.get("error", "").startswith("Web Search is disabled.") for e in events
        )
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
async def test_composer_command_prefixes_are_removed_from_model_messages(
    agent, monkeypatch
):
    captured = script(monkeypatch, [[{"content": "Done", "done": True}]])
    command = "/think Explain this code:\n\n    return value"
    await run(
        [
            {"role": "user", "content": "/imagine A forest"},
            {"role": "assistant", "content": "Done."},
            {"role": "user", "content": command},
        ],
        trace_user_message=command,
    )
    contents = [message["content"] for message in captured[0]["messages"]]
    assert "A forest" in contents
    assert "Explain this code:\n\n    return value" in contents
    assert command not in contents


@pytest.mark.asyncio
async def test_nothink_applies_to_each_reply_round_but_not_the_next_turn(
    agent, monkeypatch
):
    captured = script(
        monkeypatch,
        [
            [{"tool_calls": [call({"input": "hello"})], "done": True}],
            [{"content": "Done.", "done": True}],
            [{"content": "Next reply.", "done": True}],
        ],
    )
    user = {"role": "user", "content": "/nothink Use echo"}
    await run([user], trace_user_message=user["content"], think=True)
    assert agent.executed == [{"input": "hello"}]
    assert [round_request["think"] for round_request in captured] == [False, False]
    assert any(
        message["role"] == "user" and message["content"] == "Use echo"
        for message in captured[0]["messages"]
    )

    await run(
        [
            user,
            {"role": "assistant", "content": "Done."},
            {"role": "user", "content": "Another question"},
        ],
        think=True,
    )
    assert captured[-1]["think"] is True


@pytest.mark.asyncio
async def test_sources_lists_current_temporary_attachments_without_inference(
    agent, monkeypatch
):
    import uuid
    from app.services.chat.temporary import Attachment, TemporaryChat

    session = TemporaryChat(uuid.uuid4())
    current_id = uuid.uuid4()
    session.attachments.extend(
        [
            Attachment(uuid.uuid4(), "older.txt", b"Older", False, 0, [], 1),
            Attachment(
                current_id,
                "current.txt",
                b"Current",
                False,
                1,
                [],
                1,
                created_at=datetime(2026, 11, 12),
            ),
            Attachment(uuid.uuid4(), "photo.png", b"Photo", True, 1, [], 0),
        ]
    )
    captured = script(monkeypatch, [])
    events = await run(
        [{"role": "user", "content": "/sources"}],
        temporary=True,
        temporary_chat=session,
        attachment_ids=[current_id],
    )
    assert events[0]["message"]["content"] == "**Chat attachments**\n\n- current.txt"
    result = events[1]["tool_call"]
    assert result["toolName"] == "list_search_sources"
    assert json.loads(result["output"])["sources"] == [
        {
            "id": str(current_id),
            "name": "current.txt",
            "kind": "document",
            "size": 7,
            "pages": 1,
            "chunks": 0,
            "createdAt": 1794441600000,
        },
    ]
    assert events[-1] == {"event": "done"}
    assert captured == []


@pytest.mark.asyncio
@pytest.mark.parametrize("temporary", [False, True])
async def test_coder_command_delegates_directly_only_in_saved_chat(
    agent, monkeypatch, temporary
):
    import uuid

    from app.agent.coder.agent import CoderAgent

    registry = ToolRegistry()
    coder = CoderAgent()
    coder.execute = AsyncMock(return_value=ToolResult(True, "Workspace task complete."))
    registry.register(coder)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    captured = script(
        monkeypatch, [[{"content": "Done.", "done": True}]] if not temporary else []
    )
    ident = str(uuid.uuid4())
    task = "Implement the health endpoint.\nKeep it public."
    events = await run(
        [{"role": "user", "content": f"/coder {task}"}],
        conversation_id=ident,
        temporary=temporary,
    )
    if temporary:
        coder.execute.assert_not_awaited()
        assert not captured
        assert any(
            e.get("error") == "Save this chat before using /coder." for e in events
        )
    else:
        coder.execute.assert_awaited_once()
        args = coder.execute.await_args.kwargs
        assert args["task"] == args["_user_request"] == task
        assert args["conversation_id"] == ident
        assert "Workspace task complete." in json.dumps(captured[0]["messages"])
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("has_table", [True, False])
async def test_tables_can_be_asked_only_when_a_file_has_one(agent, monkeypatch, has_table):
    from app.agent.tools.query_tables import QueryTablesTool

    registry = ToolRegistry()
    registry.register(RagSearchTool())
    registry.register(QueryTablesTool())
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(config_store, "get_all_tool_configs", lambda: {})
    monkeypatch.setattr(config_store, "get_tool_config", lambda _: None)
    text = "Product,Price\nLamp,40\nChair,85.5" if has_table else "Lamps cost 40."
    name = "prices.csv" if has_table else "prices.txt"
    chat = TemporaryChat(uuid.uuid4())
    chunks = [(uuid.uuid4(), Chunk(text, 0, 1))]
    chat.attachments = [Attachment(uuid.uuid4(), name, text.encode(), False, 0, chunks, 1)]
    question = {"sql": "select sum(price) as total from t1"}
    rounds = [[{"tool_calls": [call(question, name="query_tables")], "done": True}]]
    captured = script(
        monkeypatch, [*(rounds if has_table else []), [{"content": "125.5", "done": True}]]
    )

    events = await run(
        [{"role": "user", "content": "What is the total of the prices?"}],
        temporary=True,
        temporary_chat=chat,
    )

    offered = {schema["function"]["name"] for schema in captured[0]["tools"]}
    assert "rag_search" in offered
    assert ("query_tables" in offered) is has_table
    # The names are known before the first query.
    assert ("t1(product text, price number)" in json.dumps(captured[0]["messages"])) is has_table
    assert events[-1]["event"] == "done"
    if has_table:
        assert "| 125.5 |" in json.dumps(captured[1]["messages"])
        shown = [event["tool_call"] for event in events if event["event"] == "tool_call"][-1]
        assert (shown["type"], shown["status"]) == ("tables", "completed")
        assert (shown["code"], shown["language"]) == (question["sql"], "sql")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question, hinted",
    [
        ("Put the total of every invoice in an Excel file.", True),
        ("What does the invoice say about delivery?", False),
    ],
)
async def test_a_search_for_an_excel_file_leads_to_the_extraction(
    agent, monkeypatch, question, hinted
):
    from app.agent.tools.excel_gen import ExcelGenTool
    from app.agent.tools.extract_fields import ExtractFieldsTool

    registry = ToolRegistry()
    for tool in (RagSearchTool(), ExtractFieldsTool(), ExcelGenTool()):
        registry.register(tool)
    monkeypatch.setattr(service, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(
        service, "_select_tools", lambda q: routing.select_tools(q, registry, defaults(registry))
    )
    chat = TemporaryChat(uuid.uuid4())
    text = "Invoice A-1, total 40"
    chunks = [(uuid.uuid4(), Chunk(text, 0, 1))]
    chat.attachments = [Attachment(uuid.uuid4(), "a.txt", text.encode(), False, 0, chunks, 1)]
    search = call({"query": "invoice total"}, name="rag_search")
    captured = script(
        monkeypatch,
        [[{"tool_calls": [search], "done": True}], [{"content": "Done.", "done": True}]],
    )
    await run([{"role": "user", "content": question}], temporary=True, temporary_chat=chat)
    result = next(m["content"] for m in captured[1]["messages"] if m["role"] == "tool")
    assert text in result
    # After the end of the untrusted block, where the model may follow it.
    assert ("call extract_fields now" in result.split("END_UNTRUSTED")[1]) is hinted

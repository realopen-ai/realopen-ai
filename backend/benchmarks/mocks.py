"""Benchmark tools: production schemas and validation, without side effects."""

import copy
import json
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.agent.base import ToolCall, ToolRegistry, ToolResult, get_tool_registry
from app.agent.tools import flashcards, pptx_gen, quizzes
from app.config import settings
from app.services.artifacts import pptx_gen as pptx_service
from app.services.documents import libreoffice
from app.services.web.search import format_results

from benchmarks.evaluator import BOOKKEEPING

# These validate or write inside execute(), so run them and stub only storage.
VALIDATING = {"create_quiz", "create_flashcard_deck", "use_pptx_gen"}


def canned(tool, responses):
    """Copy a tool, keeping its schema and replacing only execution."""
    mock = copy.copy(tool)
    remaining = list(responses)

    async def execute(**arguments):
        if not remaining:
            return ToolResult(False, f"{tool.get_display_name()} is temporarily unavailable.")
        response = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        call = ToolCall(
            id=f"tc-{uuid.uuid4().hex}",
            type=tool.tool_type,
            name=tool.name,
            title=tool.get_display_name(),
            status="completed",
        )
        output = response.output
        if response.results is not None:
            call.web_results = [item.model_dump() for item in response.results]
            output = format_results(arguments.get("query", ""), call.web_results, {})
        if response.artifact is not None:
            artifact = {"artifact_id": str(uuid.uuid4()), "version": 1, **response.artifact}
            call.gen_results = [artifact]
            output = f"{output}\nArtifact: {json.dumps(artifact)}"
        call.output = output
        return ToolResult(response.success, output, call)

    mock.execute = execute
    if hasattr(tool, "get_dynamic_description"):
        # The real description lists templates from the database.
        mock.get_dynamic_description = AsyncMock(
            return_value="Available templates: corporate, modern, elegant"
        )
    return mock


def build_registry(case):
    """Mock every action tool. Optional modules stay off, as in a fresh install."""
    optional = {
        name
        for module in settings.get_modules().values()
        if not module.required
        for name in module.tools
    }
    tools = {t.name: t for t in get_tool_registry().all_tools() if t.name not in optional}
    if unknown := {*case.tools, *case.expect.required_tools} - tools.keys():
        raise ValueError(f"{case.id}: unknown tools {sorted(unknown)}")
    registry = ToolRegistry()
    for name, tool in tools.items():
        real = name in BOOKKEEPING or (name in VALIDATING and name not in case.tools)
        registry.register(tool if real else canned(tool, case.tools.get(name, [])))
    return registry


def stub_saves(session, decks):
    """Accept validated quizzes and flashcards without storing them.

    Presentations are really written and drawn, into the disposable data
    directory. Their Markdown is added to *decks* for the deck checks.
    """

    def keep_deck(_directory, _report_id, source, *_rest):
        decks.append(source)

    async def template_names():
        return list(pptx_service.BUILTIN_THEMES)

    async def template_catalog():
        return pptx_service._builtin_theme_catalog()

    async def save_quiz(_db, body):
        return SimpleNamespace(id=uuid.uuid4(), title=body.title, questions=body.questions)

    async def create_deck(_db, body):
        return SimpleNamespace(id=uuid.uuid4(), title=body.title)

    stack = ExitStack()
    for module, save in ((quizzes, save_quiz), (flashcards, create_deck)):
        stack.enter_context(patch.object(module, "async_session_factory", session))
        stack.enter_context(patch.object(module, "attach_generated", AsyncMock()))
        stack.enter_context(patch.object(module, save.__name__, save))
    for target, name, value in (
        (pptx_gen, "_get_available_templates_from_db", template_names),
        (pptx_gen, "_get_templates_with_descriptions", template_catalog),
        (pptx_service, "capture_source", keep_deck),
        (libreoffice, "is_available", lambda: False),
    ):
        stack.enter_context(patch.object(target, name, value))
    return stack

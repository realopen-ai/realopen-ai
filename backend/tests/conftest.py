"""
Pytest fixtures + environment setup for the RAG test suite.

These tests are designed to run without a live database or Ollama — they
exercise the pure-function pieces of the RAG pipeline (extraction,
chunking, source formatting) and use unittest.mock to stub out the
embedding + DB layers for the search/ingestion flow tests.

The DATABASE_URL env var must be set BEFORE app.db.session is imported,
otherwise create_async_engine() raises at import time. We FORCE a
placeholder postgres URL — it's never actually used because each test
that would touch the DB mocks the session factory. We use os.environ[]
(not setdefault) because the shell environment may already have a
DATABASE_URL pointing at a SQLite file (from a sibling project) that
asyncpg can't parse.
"""

import sqlite3
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

# Force a placeholder DATABASE_URL so create_async_engine doesn't blow up
# at import time. The tests that need a real DB session mock
# async_session_factory, so this URL is never actually connected to.
# We use postgresql+asyncpg because asyncpg is installed (the real
# production driver) — create_async_engine is lazy, so it won't actually
# try to connect until a session is opened (which our tests never do).
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost:5432/test"
# A port that nothing uses: tests must not reach the models of a running Ollama.
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"
# Tests of the agent expect the tools that keywords choose; test_tool_meaning.py
# covers the choice by meaning.
os.environ["AGENT_TOOLS_BY_MEANING"] = "false"
# Planning is another call of the model; test_agent_planner.py turns it on.
os.environ["AGENT_PLANNER"] = "false"
# Tests replace parts of the reading; test_document_reader.py uses the program.
os.environ["DOCUMENT_READER_PROCESS"] = "false"
os.environ.setdefault("HARDWARE_PROFILE", "cpu_small")

# Make sure the backend app package is importable when running tests
# from the backend/ directory (or from the project root).
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
# The native runtime lives in scripts/. Backend modules keep priority over it.
sys.path.append(str(BACKEND_ROOT.parent / "scripts"))


@pytest.fixture(autouse=True)
def isolated_tool_capabilities(tmp_path):
    """Tests must neither consume nor change learned real-model capabilities."""
    from app.services.agent_runtime import tool_capabilities

    # Do not depend on pytest's shared monkeypatch fixture here: changing its
    # setup order can invert teardown of nested API-client monkeypatches.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            tool_capabilities, "_directory", lambda: tmp_path / "tool_capabilities"
        )
        yield


def pytest_configure(config):
    """Initialize built-in tools explicitly before collecting registry consumers."""
    from app.agent.bootstrap import register_tools

    register_tools()


@pytest.fixture(autouse=True)
def excel_calculation():
    """Skip the LibreOffice calculation of each workbook; gives the real one."""
    from app.services.artifacts import excel_recalc

    async def unavailable(*args, **kwargs):
        return None

    real = excel_recalc.convert_legacy_document
    # Not the shared monkeypatch fixture, for the reason given above.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(excel_recalc, "convert_legacy_document", unavailable)
        yield real


@event.listens_for(Engine, "connect")
def _word_stems_in_sqlite(connection, record):
    """Passages are saved with a PostgreSQL function that SQLite does not have."""
    if isinstance(connection, sqlite3.Connection):
        connection.create_function("to_tsvector", 2, lambda config, words: words)

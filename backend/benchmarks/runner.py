"""Run cases through the production agent loop in an isolated process."""

import asyncio
import time
from contextlib import ExitStack, aclosing, asynccontextmanager, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import event

from app.agent import service, tracing
from app.agent.tools import config_store
from app.config import settings
from app.db.session import engine
from app.services.agent_runtime.context_compactor import context_budget
from app.services.inference import providers

from benchmarks.evaluator import score
from benchmarks.mocks import build_registry, stub_saves


class DatabaseBlocked(RuntimeError):
    pass


@asynccontextmanager
async def empty_session():
    """A session for a user with no projects, documents or memories."""
    yield SimpleNamespace(
        commit=AsyncMock(), scalar=AsyncMock(return_value=None), get=AsyncMock(return_value=None)
    )


@contextmanager
def block_database():
    """Fail and record any connection. The loop tolerates some database errors,
    so raising alone could hide one."""
    attempts = []

    def refuse(*_args):
        attempts.append(True)
        raise DatabaseBlocked("Benchmarks must not open a database connection")

    event.listen(engine.sync_engine, "do_connect", refuse)
    try:
        yield attempts
    finally:
        event.remove(engine.sync_engine, "do_connect", refuse)


@contextmanager
def isolated(case, trace_dir, seed):
    """Replace external dependencies only; the loop itself is untouched."""
    registry = build_registry(case)
    stream_chat = providers.stream_chat
    chat_once = providers.chat_once
    traces = []
    decks = []
    enqueue = tracing.enqueue

    def seeded_stream(*args, **kwargs):
        kwargs["options"] = {**(kwargs.get("options") or {}), "seed": seed}
        return stream_chat(*args, **kwargs)

    def seeded_chat(*args, **kwargs):
        kwargs["options"] = {**(kwargs.get("options") or {}), "seed": seed}
        return chat_once(*args, **kwargs)

    def capture(trace):
        traces.append(trace.data)
        enqueue(trace)

    with ExitStack() as stack:
        for target, name, value in (
            (service, "get_tool_registry", lambda: registry),
            (config_store, "get_tool_registry", lambda: registry),
            (config_store, "_cache", {}),
            (service, "async_session_factory", empty_session),
            (service, "catalog", AsyncMock(return_value={"items": []})),
            (service, "for_conversation", AsyncMock(return_value=None)),
            (service, "get_relevant_memories", AsyncMock(return_value=[])),
            (service, "_document_tables", AsyncMock(return_value=(False, ""))),
            (service, "build_cross_session_context", AsyncMock(return_value="")),
            (service.skill_store, "routing_catalog", lambda _role: ""),
            (service.connected_tools, "for_request", AsyncMock(return_value={})),
            (providers, "stream_chat", seeded_stream),
            (providers, "chat_once", seeded_chat),
            (tracing, "enqueue", capture),
            (settings, "AGENT_TRACE_ENABLED", True),
            (settings, "AGENT_TRACE_DIR", str(trace_dir)),
        ):
            stack.enter_context(patch.object(target, name, value))
        stack.enter_context(stub_saves(empty_session, decks))
        attempts = stack.enter_context(block_database())
        yield traces, attempts, decks


async def run_case(case, model, trace_dir, *, seed=0, think=None):
    messages = [*case.history, {"role": "user", "content": case.message}]
    started = time.monotonic()
    timed_out = False
    error = None
    with isolated(case, trace_dir, seed) as (traces, attempts, decks):
        try:
            async with asyncio.timeout(case.timeout):
                async with aclosing(
                    service.run_agent_stream(messages, model=model, think=think)
                ) as stream:
                    async for _ in stream:
                        pass
        except TimeoutError:
            timed_out = True
        except Exception as exc:  # One broken case must not stop the suite.
            error = f"{type(exc).__name__}: {exc}"
    seconds = round(time.monotonic() - started, 3)
    run = {
        "case": case.id,
        "category": case.category,
        "seed": seed,
        "seconds": seconds,
        "checks": [],
        "first_call_valid": None,
        "rounds": 0,
        "tool_calls": [],
    }
    if not traces:
        return {**run, "status": "error", "error": error or "No trace was recorded"}
    if attempts:
        error = "The run tried to open a database connection"
    deck = decks[-1] if decks else None
    return {**run, **score(case, traces[0], deck=deck, timed_out=timed_out, error=error)}


async def warm_up(model):
    """Load the model first so its load time is not charged to the first case."""
    options = {"num_predict": 1, "num_ctx": context_budget(model).window}
    async for _ in providers.stream_chat(
        model, [{"role": "user", "content": "Hi"}], think=False, options=options
    ):
        pass


async def run_suite(cases, model, trace_dir, *, repeat=1, seed=0, think=None, progress=None):
    runs = []
    try:
        # Interleave repeats so slowdowns do not land on a single case.
        for attempt in range(repeat):
            for case in cases:
                run = await run_case(case, model, trace_dir, seed=seed + attempt, think=think)
                runs.append(run)
                if progress:
                    progress(len(runs), len(cases) * repeat, run)
    finally:
        await tracing.flush_traces()
    return runs

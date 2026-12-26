"""Run queued prompts without depending on an open browser."""

import asyncio
import json
import logging
import time
from contextlib import aclosing

from sqlalchemy import text

from app.agent.service import run_agent_stream
from app.core.prompt_security import untrusted_context_message
from app.db.models import AutomationRun, Message, Project
from app.db.session import async_session_factory, engine
from app.services.automations.events import notify_chats_changed
from app.services.automations.findings import (
    recent_findings,
    remember_findings,
    render_new_findings,
    verify_findings,
)
from app.services.automations.queue import claim_next, enqueue_due, utc_now
from app.services.chat.conversations import add_message, create_conversation
from app.services.chat.blocks import BlockBuilder
from app.services.chat.streams import get_stream, start_stream
from app.services.inference import model_prefs
from app.services.interface_settings import interface_language

logger = logging.getLogger(__name__)
EXECUTION_LOCK = text("SELECT pg_try_advisory_xact_lock(hashtext('realopen:automation-worker'))")
POLL_INTERVAL = 2
RUN_TIMEOUT = 1200


class ProjectUnavailable(Exception):
    pass


async def start_result_chat(run, model):
    async with async_session_factory.begin() as db:
        if (
            run.project_id is not None
            and await db.get(Project, run.project_id, with_for_update=True) is None
        ):
            raise ProjectUnavailable
        stored = await db.get(AutomationRun, run.id, with_for_update=True)
        if stored is None or stored.status != "running":
            return None
        conversation = await create_conversation(
            db, title=run.name, model=model, project_id=run.project_id
        )
        await add_message(db, conversation.id, "user", run.prompt)
        assistant = await add_message(
            db, conversation.id, "assistant", "", model=model, completion_status="streaming"
        )
        stored.conversation_id = conversation.id
        stored.assistant_message_id = assistant.id
        return conversation.id


async def generate(run, model, conversation_id, builder):
    messages = [{"role": "user", "content": run.prompt}]
    monitoring = run.notify_new_findings
    if monitoring:
        async with async_session_factory() as db:
            previous = await recent_findings(db, run.automation_id)
        messages.append(
            untrusted_context_message(
                "previous automation findings", json.dumps(previous, ensure_ascii=False)
            )
        )
    source = run_agent_stream(
        messages,
        model=model,
        conversation_id=str(conversation_id),
        interaction_mode="automation",
        automation_project_id=run.project_id,
        automation_new_findings=monitoring,
        trace_user_message=run.prompt,
    )
    async with aclosing(source):
        async for chunk in source:
            data = chunk.strip().removeprefix("data: ")
            if not data or data == "[DONE]":
                continue
            event = json.loads(data)
            kind = event.get("event")
            if kind == "error":
                raise RuntimeError("The automation agent reported a generation error.")
            builder.apply_agent_event(event)
            # This run commits one final snapshot. Round boundaries must not
            # advance the reconnect cursor before the blocks are in the DB.
            if kind in {"done", "generation_done", "persistence_checkpoint"}:
                continue
            if not monitoring or kind != "message":
                yield chunk
    if not builder.get_text_content().strip() and not builder.deliverables:
        raise RuntimeError("The automation agent returned an empty response.")


async def finish(run_id, builder, error, *, findings=None, left_out=()):
    builder.finish_open_thinking()
    rendered = None
    has_new_findings = False
    async with async_session_factory.begin() as db:
        stored = await db.get(AutomationRun, run_id, with_for_update=True)
        if stored is None or stored.status != "running":
            return
        if stored.assistant_message_id is not None:
            assistant = await db.get(Message, stored.assistant_message_id, with_for_update=True)
            if assistant is not None:
                if stored.notify_new_findings:
                    if error is None and findings is not None:
                        new = await remember_findings(db, stored.automation_id, findings, utc_now())
                        stored.new_findings_count = len(new)
                        has_new_findings = bool(new)
                        rendered = render_new_findings(new, left_out, await interface_language(db))
                    builder.replace_text(rendered or "")
                assistant.content = builder.get_text_content()
                assistant.blocks = builder.to_db_blocks()
                assistant.deliverables = builder.deliverables or None
                assistant.generation_duration = builder.generation_duration
                if error == "stopped":
                    assistant.completion_status = "interrupted"
                else:
                    assistant.completion_status = "completed" if error is None else "error"
            else:
                error = error or "generation_failed"
        elif error is None:
            error = "generation_failed"
        stored.status = "succeeded" if error is None else "failed"
        stored.error = error
        stored.finished_at = utc_now()
    if has_new_findings:
        notify_chats_changed()
    return rendered


def stream_event(event, **payload):
    return "data: " + json.dumps({"event": event, **payload}) + "\n\n"


async def result_events(run, model, conversation_id, builder):
    started = time.monotonic()
    error = None
    findings, left_out = None, []
    if run.notify_new_findings:
        yield stream_event("automation_monitoring")
    try:
        deadline = asyncio.get_running_loop().time() + RUN_TIMEOUT
        async with aclosing(generate(run, model, conversation_id, builder)) as chunks:
            while True:
                async with asyncio.timeout_at(deadline):
                    chunk = await anext(chunks, None)
                if chunk is None:
                    break
                yield chunk
        if run.notify_new_findings:
            findings, left_out = verify_findings(builder)
    except asyncio.CancelledError:
        stream = get_stream(str(conversation_id))
        if not stream or not stream.cancel_requested:
            raise
        error = "stopped"
    except TimeoutError:
        error = "timed_out"
    except ValueError:
        if not run.notify_new_findings:
            logger.exception("Automation run returned invalid data (%s)", run.id)
        error = "verification_failed" if run.notify_new_findings else "generation_failed"
    except Exception:
        logger.exception("Automation run failed (%s)", run.id)
        error = "generation_failed"

    error_text = None
    if error == "timed_out":
        error_text = "This automation timed out."
    elif error == "generation_failed":
        error_text = "This automation could not complete."
    elif error == "verification_failed":
        error_text = "This check could not verify its findings. See the tool activity for details."
    if error_text:
        builder.on_error(error_text)
    builder.generation_duration = round(time.monotonic() - started, 3)
    rendered = await finish(run.id, builder, error, findings=findings, left_out=left_out)
    if rendered:
        yield stream_event("message", message={"role": "assistant", "content": rendered})
    if error == "stopped":
        yield stream_event("interrupted")
    elif error_text:
        yield stream_event("error", error=error_text)
    yield stream_event("generation_done", generationDuration=builder.generation_duration)
    yield "data: [DONE]\n\n"


async def execute(run):
    try:
        async with asyncio.timeout(RUN_TIMEOUT):
            model = await model_prefs.resolve_chat_request_model("default")
            conversation_id = await start_result_chat(run, model)
    except ProjectUnavailable:
        await finish(run.id, BlockBuilder(), "project_unavailable")
        return
    except TimeoutError:
        await finish(run.id, BlockBuilder(), "timed_out")
        return
    except Exception:
        logger.exception("Could not start automation run (%s)", run.id)
        await finish(run.id, BlockBuilder(), "generation_failed")
        return
    if conversation_id is None:
        return

    builder = BlockBuilder()
    stream = await start_stream(
        str(conversation_id),
        result_events(run, model, conversation_id, builder),
        replace_existing=False,
        replaceable=False,
    )
    notify_chats_changed()
    try:
        await stream.task
    except asyncio.CancelledError:
        # A stop can land before the stream generator sees the cancellation.
        if asyncio.current_task().cancelling() or not stream.cancel_requested:
            raise
        await finish(run.id, builder, "stopped")
        await stream.publish(stream_event("interrupted"))
        await stream.publish("data: [DONE]\n\n")
        await stream.finish()


async def work_once():
    # A transaction-scoped advisory lock is released if the worker disconnects,
    # and keeps multiple backend processes from generating at the same time.
    async with engine.begin() as lock:
        if not await lock.scalar(EXECUTION_LOCK):
            return False
        async with async_session_factory.begin() as db:
            run = await claim_next(db, utc_now())
        if run is None:
            return False
        await execute(run)
        return True


async def schedule_once():
    async with async_session_factory.begin() as db:
        await enqueue_due(db, utc_now())


async def poll(action):
    while True:
        try:
            if await action():
                continue
        except Exception:
            logger.warning("Automation queue poll failed", exc_info=True)
        await asyncio.sleep(POLL_INTERVAL)


async def monitor():
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(poll(schedule_once))
        tasks.create_task(poll(work_once))

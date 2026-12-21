"""Keep durable schedule and run state in PostgreSQL."""

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.db.models import Automation, AutomationRun, Message
from app.services.automations.schedule import due_window


def run_values(automation, now):
    return {
        "automation_id": automation.id,
        "name": automation.name,
        "prompt": automation.prompt,
        "project_id": automation.project_id,
        "notify_new_findings": automation.notify_new_findings,
        "status": "queued",
        "queued_at": now,
    }


async def enqueue_due(db, now):
    due = await db.scalars(
        select(Automation)
        .where(Automation.enabled.is_(True), Automation.next_run_at <= now)
        .order_by(Automation.next_run_at, Automation.id)
        .with_for_update(skip_locked=True)
    )
    for automation in due:
        latest, following = due_window(
            automation.starts_at, automation.timezone, automation.frequency, now
        )
        await db.execute(
            insert(AutomationRun)
            .values(**run_values(automation, now), scheduled_for=latest)
            .on_conflict_do_nothing(constraint="uq_automation_runs_occurrence")
        )
        automation.next_run_at = following


async def claim_next(db, now):
    # The worker holds the database-wide execution lock. Any row still
    # running belongs to a process that lost that lock before finalizing.
    interrupted = await db.scalars(
        update(AutomationRun)
        .where(AutomationRun.status == "running")
        .values(status="failed", error="interrupted", finished_at=now)
        .returning(AutomationRun.assistant_message_id)
    )
    message_ids = [ident for ident in interrupted if ident is not None]
    if message_ids:
        await db.execute(
            update(Message)
            .where(Message.id.in_(message_ids))
            .values(completion_status="interrupted")
        )
    run = await db.scalar(
        select(AutomationRun)
        .where(AutomationRun.status == "queued")
        .order_by(AutomationRun.queued_at, AutomationRun.scheduled_for, AutomationRun.id)
        .limit(1)
        .with_for_update()
    )
    if run is not None:
        run.status = "running"
        run.started_at = now
    return run


def utc_now():
    return datetime.now(UTC)

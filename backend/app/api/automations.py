"""Manage schedules, enqueue manual runs, and browse automation history."""

from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, NaiveDatetime, StringConstraints, field_validator
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Automation, AutomationRun, Project
from app.db.session import get_db
from app.services.automations.events import subscribe
from app.services.automations.queue import run_values, utc_now
from app.services.automations.schedule import due_window, first_occurrence

router = APIRouter(prefix="/automations", tags=["automations"])
Database = Annotated[AsyncSession, Depends(get_db)]
HISTORY_PAGE_SIZE = 30


class AutomationSettings(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
    frequency: Literal["once", "daily", "weekly"]
    starts_at: NaiveDatetime
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    project_id: UUID | None = None
    notify_new_findings: bool = False

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Choose a valid IANA timezone.") from exc
        return value

    @field_validator("starts_at")
    @classmethod
    def validate_start(cls, value):
        if not 2 <= value.year <= 9998:
            raise ValueError("Choose a date between years 2 and 9998.")
        return value


class AutomationState(BaseModel):
    enabled: bool


def automation_response(row):
    return {
        "id": row.id,
        "name": row.name,
        "prompt": row.prompt,
        "project_id": row.project_id,
        "frequency": row.frequency,
        "starts_at": row.starts_at,
        "timezone": row.timezone,
        "next_run_at": row.next_run_at,
        "enabled": row.enabled,
        "notify_new_findings": row.notify_new_findings,
    }


def run_response(run):
    return {
        "id": run.id,
        "automation_id": run.automation_id,
        "name": run.name,
        "status": run.status,
        "scheduled_for": run.scheduled_for,
        "queued_at": run.queued_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "conversation_id": run.conversation_id,
        "error": run.error,
        "new_findings_count": run.new_findings_count,
    }


async def require_project(db, project_id):
    if project_id is not None and await db.get(Project, project_id) is None:
        raise HTTPException(404, "Project not found.")


async def require_automation(db, automation_id):
    row = await db.get(Automation, automation_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Automation not found.")
    return row


@router.get("")
async def list_automations(db: Database):
    rows = await db.scalars(
        select(Automation).order_by(Automation.created_at.desc(), Automation.id)
    )
    return {"automations": [automation_response(row) for row in rows]}


@router.post("", status_code=201)
async def create_automation(body: AutomationSettings, db: Database):
    await require_project(db, body.project_id)
    row = Automation(
        **body.model_dump(),
        enabled=True,
        created_at=utc_now(),
        next_run_at=first_occurrence(body.starts_at, body.timezone),
    )
    db.add(row)
    await db.flush()
    return automation_response(row)


@router.get("/events")
async def automation_events():
    return StreamingResponse(
        subscribe(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/notifications")
async def list_notifications(db: Database):
    rows = await db.execute(
        select(
            AutomationRun.assistant_message_id.label("response_id"),
            AutomationRun.conversation_id,
            AutomationRun.name,
            AutomationRun.new_findings_count.label("count"),
        )
        .where(
            AutomationRun.status == "succeeded",
            AutomationRun.new_findings_count > 0,
            AutomationRun.conversation_id.is_not(None),
            AutomationRun.assistant_message_id.is_not(None),
        )
        .order_by(AutomationRun.finished_at.desc(), AutomationRun.id)
        .limit(HISTORY_PAGE_SIZE)
    )
    return {"notifications": [dict(row) for row in rows.mappings()]}


@router.get("/runs")
async def list_runs(
    db: Database,
    offset: Annotated[int, Query(ge=0)] = 0,
    automation_id: UUID | None = None,
):
    status_order = case(
        (AutomationRun.status == "running", 0),
        (AutomationRun.status == "queued", 1),
        else_=2,
    )
    query = select(AutomationRun)
    if automation_id is not None:
        query = query.where(AutomationRun.automation_id == automation_id)
    rows = list(
        await db.scalars(
            query.order_by(
                status_order,
                case((AutomationRun.status == "queued", AutomationRun.queued_at)).asc(),
                case((AutomationRun.status == "queued", AutomationRun.scheduled_for)).asc(),
                AutomationRun.queued_at.desc(),
                AutomationRun.id,
            )
            .offset(offset)
            .limit(HISTORY_PAGE_SIZE + 1)
        )
    )
    return {
        "runs": [run_response(run) for run in rows[:HISTORY_PAGE_SIZE]],
        "more": len(rows) > HISTORY_PAGE_SIZE,
    }


@router.put("/{automation_id}")
async def update_automation(automation_id: UUID, body: AutomationSettings, db: Database):
    await require_project(db, body.project_id)
    row = await require_automation(db, automation_id)
    if (row.starts_at, row.timezone, row.frequency) != (
        body.starts_at,
        body.timezone,
        body.frequency,
    ):
        row.next_run_at = first_occurrence(body.starts_at, body.timezone)
    settings = body.model_dump()
    if "notify_new_findings" not in body.model_fields_set:
        settings.pop("notify_new_findings")
    for key, value in settings.items():
        setattr(row, key, value)
    return automation_response(row)


@router.patch("/{automation_id}/state")
async def set_state(automation_id: UUID, body: AutomationState, db: Database):
    row = await require_automation(db, automation_id)
    now = utc_now()
    if (
        body.enabled
        and not row.enabled
        and row.frequency != "once"
        and row.next_run_at is not None
        and row.next_run_at <= now
    ):
        # Catching up is for a computer that was off, not for a chosen pause.
        _, row.next_run_at = due_window(row.starts_at, row.timezone, row.frequency, now)
    row.enabled = body.enabled
    return automation_response(row)


@router.post("/{automation_id}/runs", status_code=202)
async def run_now(automation_id: UUID, db: Database):
    row = await require_automation(db, automation_id)
    await require_project(db, row.project_id)
    run = AutomationRun(**run_values(row, utc_now()))
    db.add(run)
    await db.flush()
    return run_response(run)


@router.delete("/{automation_id}", status_code=204)
async def delete_automation(automation_id: UUID, db: Database):
    row = await require_automation(db, automation_id)
    pending = await db.scalars(
        select(AutomationRun.status)
        .where(
            AutomationRun.automation_id == automation_id,
            AutomationRun.status.in_(("queued", "running")),
        )
        .with_for_update()
    )
    if "running" in pending:
        raise HTTPException(
            409, "Wait for the active run to finish before deleting this automation."
        )
    await db.delete(row)

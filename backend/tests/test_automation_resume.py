"""Resuming an automation waits for its next time instead of catching up."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api import automations

NOW = datetime(2026, 12, 24, 20, tzinfo=UTC)
MISSED = datetime(2026, 12, 1, 7, tzinfo=UTC)


async def _set_state(monkeypatch, request=True, **changes):
    row = SimpleNamespace(
        id=uuid.uuid4(),
        name="Morning news",
        prompt="Summarize the news",
        project_id=None,
        frequency="daily",
        starts_at=datetime(2026, 11, 1, 8),
        timezone="Europe/Paris",
        next_run_at=MISSED,
        enabled=False,
        notify_new_findings=False,
    )
    for name, value in changes.items():
        setattr(row, name, value)
    monkeypatch.setattr(automations, "require_automation", AsyncMock(return_value=row))
    monkeypatch.setattr(automations, "utc_now", lambda: NOW)
    state = automations.AutomationState(enabled=request)
    return await automations.set_state(row.id, state, AsyncMock())


@pytest.mark.asyncio
@pytest.mark.parametrize("frequency,day", [("daily", 25), ("weekly", 27)])
async def test_resuming_skips_the_times_missed_while_paused(monkeypatch, frequency, day):
    result = await _set_state(monkeypatch, frequency=frequency)
    assert result["enabled"] is True
    assert result["next_run_at"] == datetime(2026, 12, day, 7, tzinfo=UTC)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"next_run_at": datetime(2026, 12, 30, 7, tzinfo=UTC)},  # still to come
        {"frequency": "once"},  # would never run otherwise
        {"enabled": True},  # was not paused: a real catch-up
        {"next_run_at": None, "frequency": "once"},  # already done
    ],
)
async def test_other_schedules_keep_their_time(monkeypatch, changes):
    result = await _set_state(monkeypatch, **changes)
    assert result["next_run_at"] == changes.get("next_run_at", MISSED)


@pytest.mark.asyncio
async def test_pausing_keeps_the_schedule(monkeypatch):
    result = await _set_state(monkeypatch, request=False, enabled=True)
    assert result["enabled"] is False and result["next_run_at"] == MISSED

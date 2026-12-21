"""Resolve calendar schedules in the automation's configured local timezone."""

from datetime import UTC, timedelta
from zoneinfo import ZoneInfo


def first_occurrence(starts_at, timezone):
    return starts_at.replace(tzinfo=ZoneInfo(timezone)).astimezone(UTC)


def due_window(starts_at, timezone, frequency, now):
    """Return the latest missed occurrence and the first one after now."""
    if frequency == "once":
        return first_occurrence(starts_at, timezone), None

    zone = ZoneInfo(timezone)
    days = 1 if frequency == "daily" else 7
    local_date = now.astimezone(zone).date()
    steps = max(0, (local_date - starts_at.date()).days // days)

    def occurrence(step):
        return (starts_at + timedelta(days=days * step)).replace(tzinfo=zone).astimezone(UTC)

    latest = occurrence(steps)
    if latest > now and steps:
        steps -= 1
        latest = occurrence(steps)
    return latest, occurrence(steps + 1)

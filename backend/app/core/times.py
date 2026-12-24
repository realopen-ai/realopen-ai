"""Dates sent to the browser.

Most columns hold UTC without saying so. Python reads such a value in the time
zone of the computer, which shifts every date when the server does not run in UTC.
"""

from datetime import datetime, timezone


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def epoch(value: datetime | None) -> int:
    """Seconds since 1970, or 0 without a date."""
    return int(as_utc(value).timestamp()) if value else 0


def epoch_ms(value: datetime | None) -> int:
    """Milliseconds since 1970, or 0 without a date."""
    return int(as_utc(value).timestamp() * 1000) if value else 0


def iso(value: datetime | None) -> str | None:
    """ISO 8601 with the time zone, so the browser does not take it for local time."""
    return as_utc(value).isoformat() if value else None

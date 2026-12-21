from datetime import UTC, datetime

from app.services.automations.schedule import due_window, first_occurrence


def test_daily_catchup_returns_latest_occurrence_and_preserves_wall_clock_across_dst():
    starts_at = datetime(2026, 3, 27, 9)
    now = datetime(2026, 3, 30, 6, 59, tzinfo=UTC)

    assert first_occurrence(starts_at, "Europe/Paris") == datetime(2026, 3, 27, 8, tzinfo=UTC)
    assert due_window(starts_at, "Europe/Paris", "daily", now) == (
        datetime(2026, 3, 29, 7, tzinfo=UTC),
        datetime(2026, 3, 30, 7, tzinfo=UTC),
    )


def test_weekly_catchup_keeps_original_weekday_and_advances_at_exact_due_time():
    starts_at = datetime(2026, 4, 1, 10)
    now = datetime(2026, 4, 22, 10, tzinfo=UTC)

    assert due_window(starts_at, "UTC", "weekly", now) == (
        now,
        datetime(2026, 4, 29, 10, tzinfo=UTC),
    )


def test_one_time_catchup_keeps_the_scheduled_time():
    starts_at = datetime(2026, 2, 1, 10)
    now = datetime(2026, 4, 22, 10, tzinfo=UTC)

    assert due_window(starts_at, "UTC", "once", now) == (
        datetime(2026, 2, 1, 10, tzinfo=UTC),
        None,
    )


def test_nonexistent_spring_time_moves_forward_and_recurring_time_recovers_next_day():
    starts_at = datetime(2026, 3, 28, 2, 30)
    now = datetime(2026, 3, 29, 1, 31, tzinfo=UTC)

    assert due_window(starts_at, "Europe/Paris", "daily", now) == (
        datetime(2026, 3, 29, 1, 30, tzinfo=UTC),
        datetime(2026, 3, 30, 0, 30, tzinfo=UTC),
    )

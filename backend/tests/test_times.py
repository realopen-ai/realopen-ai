"""Dates reach the browser unchanged wherever the server runs."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from app.core.times import epoch, epoch_ms, iso


@pytest.fixture(params=["UTC", "Asia/Tokyo", "America/New_York"])
def server_zone(request, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv("TZ", request.param)
        time.tzset()
        yield
    time.tzset()


def test_stored_utc_dates_do_not_shift_with_the_server(server_zone):
    stored = datetime(2024, 5, 1, 12)
    assert epoch(stored) == 1714564800
    assert epoch_ms(stored) == 1714564800000
    assert iso(stored) == "2024-05-01T12:00:00+00:00"


def test_dates_with_a_zone_and_missing_dates():
    paris = datetime(2024, 5, 1, 14, tzinfo=timezone(timedelta(hours=2)))
    assert epoch(paris) == 1714564800
    assert iso(paris) == "2024-05-01T14:00:00+02:00"
    assert (epoch(None), epoch_ms(None), iso(None)) == (0, 0, None)

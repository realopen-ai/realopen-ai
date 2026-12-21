"""Host responses must not expose internal exception details."""

import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services.video import host as video_host


@pytest.mark.parametrize("exception", [OSError, RuntimeError, ValueError])
def test_streamed_failures_are_generic_and_details_stay_in_logs(monkeypatch, caplog, exception):
    secret = "internal-cache-path/private-token: https://private.example/resource"

    async def events(*args, **kwargs):
        yield {"event": "status", "message": "Preparing runtime"}
        raise exception(secret)

    monkeypatch.setattr(video_host.video_runtime, "local_events", events)
    app = FastAPI()
    app.include_router(video_host.router)
    with caplog.at_level(logging.ERROR), TestClient(app) as client:
        response = client.post("/v1/video/install", json={"profile": "apple_medium"})
    assert response.status_code == 200
    rows = [json.loads(line) for line in response.text.splitlines()]
    assert rows[-1] == {"event": "error", "message": "Video runtime failed. Please retry."}
    assert secret not in response.text
    assert any(record.exc_info and secret in str(record.exc_info[1]) for record in caplog.records)


def test_invalid_status_does_not_echo_exception_text(monkeypatch):
    def status(*args, **kwargs):
        raise ValueError("private internal path")

    monkeypatch.setattr(video_host.video_runtime, "local_status", status)
    app = FastAPI()
    app.include_router(video_host.router)
    with TestClient(app) as client:
        response = client.get("/v1/video/status", params={"model": "invalid"})
    assert response.status_code == 422
    assert response.json() == {"detail": "Choose a supported video model and hardware profile."}
    assert "private" not in response.text

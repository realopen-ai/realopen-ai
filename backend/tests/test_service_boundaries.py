"""Service contracts stay independent from HTTP endpoint implementations."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import images, video
from app.core import request_limits
from app.services.images import diffusion_host
from app.services.video import host


@pytest.mark.parametrize(
    "router,path",
    [
        (images.router, "/images/generate"),
        (video.router, "/studio/video/generate"),
        (diffusion_host.router, "/v1/images/generate"),
        (host.router, "/v1/video/generate"),
    ],
)
def test_generation_routes_bound_declared_and_streamed_bodies(router, path, monkeypatch):
    monkeypatch.setattr(request_limits, "MAX_IMAGE_BODY", 32)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.post(path, content=b"{}", headers={"content-length": "33"}).status_code == 413
        assert client.post(path, content=iter([b"x" * 20, b"y" * 20])).status_code == 413
        assert (
            client.post(path, content=b"{}", headers={"content-length": "invalid"}).status_code
            == 400
        )
        assert client.post(path, json={}).status_code == 422

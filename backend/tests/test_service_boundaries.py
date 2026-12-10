"""Service contracts stay independent from HTTP endpoint implementations."""

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import images, video
from app.core import request_limits
from app.services.images import diffusion_host
from app.services.video import host


def test_services_and_agents_do_not_import_http_endpoints():
    app = Path(__file__).resolve().parents[1] / "app"
    violations = []
    for root in [app / "services", app / "agent"]:
        for path in root.rglob("*.py"):
            package = ".".join(["app", *path.relative_to(app).parts[:-1]])
            for node in ast.walk(ast.parse(path.read_text())):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if node.level:
                        module = resolve_name("." * node.level + module, package)
                    names = [module, *(module + "." + alias.name for alias in node.names)]
                if any(name == "app.api" or name.startswith("app.api.") for name in names):
                    violations.append(f"{path.relative_to(app)}:{node.lineno}")
    assert not violations, "Execution code imports API endpoints: " + ", ".join(violations)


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

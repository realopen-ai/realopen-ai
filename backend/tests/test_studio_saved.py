"""Studio drafts and presets are kept by the app, not by one browser."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.studio_saved import MAX_BYTES, router
from app.db.models import AppState
from app.db.session import get_db


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    AppState.__table__.create(engine)

    class Adapter:
        def __init__(self, session):
            self.session = session

        async def get(self, model, key):
            return self.session.get(model, key)

        async def execute(self, statement):
            return self.session.execute(statement)

        async def commit(self):
            self.session.commit()

    async def dependency():
        with Session(engine) as session:
            yield Adapter(session)

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        yield client
    engine.dispose()


def test_the_last_one_saved_comes_back_with_its_version(client):
    path = "/api/studio/saved/image-draft"
    assert client.get(path).json() == {"value": None, "version": None}
    first = client.put(path, json={"value": {"prompt": "Un café"}}).json()["version"]
    second = client.put(path, json={"value": {"prompt": "منزل"}}).json()["version"]
    assert first != second
    assert client.get(path).json() == {"value": {"prompt": "منزل"}, "version": second}
    # Each has its own place.
    assert client.get("/api/studio/saved/speech-draft").json()["version"] is None


def test_unknown_names_and_large_values_are_refused(client):
    assert client.get("/api/studio/saved/other").status_code == 422
    answer = client.put("/api/studio/saved/speech-draft", json={"value": "a" * MAX_BYTES})
    assert answer.status_code == 413

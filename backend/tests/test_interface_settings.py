"""The latest theme and language, kept for browsers without their own."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.interface_settings import STATE_KEY, router
from app.db.models import AppState
from app.db.session import get_db

CHOICES = {
    "appearance": "dark",
    "contrast": "medium",
    "accentColor": "blue",
    "language": "fr",
    "speechLanguage": "app",
    "fontSize": "16px",
    "notifyDeepSearch": True,
    "completionSound": False,
    "browserCompletionNotifications": True,
    "inAppCompletionNotifications": True,
}


class Adapter:
    def __init__(self, session):
        self.session = session

    async def get(self, model, key):
        return self.session.get(model, key)

    async def execute(self, statement):
        return self.session.execute(statement)

    async def commit(self):
        self.session.commit()


@pytest.fixture
def database():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    AppState.__table__.create(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def client(database):
    async def dependency():
        with Session(database) as session:
            yield Adapter(session)

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        yield client


def test_the_latest_choices_are_kept(client):
    path = "/api/interface-settings"
    assert client.get(path).json() == {"settings": None}
    assert client.put(path, json=CHOICES).status_code == 204
    assert client.get(path).json() == {"settings": CHOICES}
    latest = {**CHOICES, "language": "ar"}
    assert client.put(path, json=latest).status_code == 204
    assert client.get(path).json() == {"settings": latest}


@pytest.mark.parametrize(
    "change",
    [{"language": "<b>"}, {"language": "x" * 21}, {"completionSound": "yes"}, {"more": 1}],
)
def test_only_short_choices_are_accepted(client, change):
    assert client.put("/api/interface-settings", json={**CHOICES, **change}).status_code == 422


def test_a_damaged_entry_counts_as_none(client, database):
    with Session(database) as session:
        session.add(AppState(key=STATE_KEY, value="{"))
        session.commit()
    assert client.get("/api/interface-settings").json() == {"settings": None}

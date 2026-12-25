"""ZIP downloads contain completed results, with safe names and bounded temporary storage."""

import asyncio
import io
import json
import threading
import zipfile
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import converter as api
from app.services.media import conversion_archive as archive, converter as media


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "root", lambda: tmp_path / "conversions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    return TestClient(app)


def saved(name="same.mp3", data=b"converted"):
    ident = uuid4()
    target = media.folder(ident)
    target.mkdir(parents=True)
    (target / "source").write_bytes(b"original")
    (target / "output").write_bytes(data)
    (target / "metadata.json").write_text(
        json.dumps({"result": {"format": "mp3", "filename": name}})
    )
    return str(ident)


def test_zip_has_unique_names_correct_contents_and_cleans_temporary_file(client, monkeypatch):
    first, second, third = (
        saved(data=b"first"),
        saved(data=b"second"),
        saved("same-2.mp3", b"third"),
    )
    built = []
    original = archive.build

    def build(ids):
        path = original(ids)
        built.append(path)
        return path

    monkeypatch.setattr(archive, "build", build)
    response = client.post("/api/studio/converter/archive", json={"ids": [first, second, third]})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(response.content)) as zipped:
        assert zipped.namelist() == ["same.mp3", "same-2.mp3", "same-2-2.mp3"]
        assert [zipped.read(name) for name in zipped.namelist()] == [b"first", b"second", b"third"]
    assert not built[0].parent.exists()
    assert (media.folder(first) / "source").read_bytes() == b"original"
    assert (media.folder(first) / "output").read_bytes() == b"first"


def test_zip_rejects_invalid_duplicate_expired_or_incomplete_results(client):
    ident = saved()
    for ids in ([], [ident, ident], ["../../etc/passwd"], [str(uuid4())] * 13):
        assert client.post("/api/studio/converter/archive", json={"ids": ids}).status_code == 422
    assert (
        client.post("/api/studio/converter/archive", json={"ids": [str(uuid4())]}).status_code
        == 404
    )
    (media.folder(ident) / "output").unlink()
    assert client.post("/api/studio/converter/archive", json={"ids": [ident]}).status_code == 404


def test_zip_enforces_total_byte_limit_and_blocks_unsafe_names_or_symlinks(
    client, monkeypatch, tmp_path
):
    first, second = saved(data=b"123"), saved(data=b"456")
    monkeypatch.setattr(archive, "MAX_ARCHIVE_BYTES", 5)
    assert (
        client.post("/api/studio/converter/archive", json={"ids": [first, second]}).status_code
        == 413
    )
    unsafe = saved("../../private.mp3")
    assert client.post("/api/studio/converter/archive", json={"ids": [unsafe]}).status_code == 404
    external = tmp_path / "external"
    external.write_bytes(b"private")
    path = media.folder(first) / "output"
    path.unlink()
    path.symlink_to(external)
    assert client.post("/api/studio/converter/archive", json={"ids": [first]}).status_code == 404
    assert external.read_bytes() == b"private"


@pytest.mark.asyncio
async def test_archive_cancellation_waits_for_writer_and_removes_temporary_files(
    client, monkeypatch
):
    ident = saved()
    started, release = threading.Event(), threading.Event()
    built = []
    original = archive.build

    def build(ids):
        started.set()
        release.wait(timeout=5)
        path = original(ids)
        built.append(path)
        return path

    monkeypatch.setattr(archive, "build", build)
    task = asyncio.create_task(archive.create([ident]))
    await asyncio.to_thread(started.wait, 5)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not built[0].parent.exists()


@pytest.mark.asyncio
async def test_archive_response_cleans_up_on_interrupted_download(client):
    ident = saved()
    path = archive.build([ident])
    response = api.ArchiveResponse(path)

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await response({"type": "http", "method": "GET", "headers": []}, receive, send)
    assert not path.parent.exists()


def test_names_in_any_language_are_kept(client):
    ids = [saved("été.mp3"), saved("رحلة-إلى-فاس.mp3")]
    response = client.post("/api/studio/converter/archive", json={"ids": ids})
    with zipfile.ZipFile(io.BytesIO(response.content)) as zipped:
        assert zipped.namelist() == ["été.mp3", "رحلة-إلى-فاس.mp3"]

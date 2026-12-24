import io
import shutil
import subprocess

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from app.api import converter as api
from app.services.media import converter, media_details

real = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is unavailable"
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(converter, "root", lambda: tmp_path / "sessions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    with TestClient(app) as value:
        yield value


def upload(client, data, name="file"):
    response = client.post("/api/studio/converter/upload", files={"file": (name, data)})
    assert response.status_code == 200, response.text
    return response.json()


def found(info):
    return {item["kind"]: item["value"] for item in info["details"]}


def photo(changes=()):
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Canon", "Canon EOS R5"
    exif[0x013B], exif[0x0131] = "Test Author", "Editor 1.0"
    exif.get_ifd(0x8769)[0x9003] = "2024:05:17 18:42:10"
    gps = {1: "N", 2: (10.0, 30.0, 0.0), 3: "W", 4: (20.0, 15.0, 36.0)}
    gps.update(changes)
    exif.get_ifd(0x8825).update(gps)
    data = io.BytesIO()
    Image.new("RGB", (40, 30), "teal").save(data, "JPEG", exif=exif)
    return data.getvalue()


@real
def test_photo_details_are_listed_and_absent_from_the_converted_file(client, tmp_path):
    info = upload(client, photo(), "photo.jpg")
    assert found(info) == {
        "location": "10.50000, -20.26000",
        "device": "Canon EOS R5",
        "author": "Test Author",
        "date": "2024-05-17 18:42",
        "software": "Editor 1.0",
    }
    for format in ("jpeg", "png", "webp"):
        response = client.post(
            f"/api/studio/converter/{info['id']}/convert", json={"format": format}
        )
        assert '"complete"' in response.text.replace(" ", ""), response.text
        result = client.get(f"/api/studio/converter/{info['id']}/download").content
        (tmp_path / "result").write_bytes(result)
        assert media_details.from_image(tmp_path / "result") == []


@real
@pytest.mark.parametrize("gps", [{2: (95.0, 0.0, 0.0)}, {2: (0.0, 0.0, 0.0), 4: (0.0, 0.0, 0.0)}])
def test_unusable_coordinates_are_left_out(client, gps):
    details = found(upload(client, photo(gps)))
    assert "location" not in details and details["author"] == "Test Author"


@real
def test_the_prompt_kept_in_a_generated_image_is_shown_on_one_short_line(client):
    texts = PngImagePlugin.PngInfo()
    texts.add_text("parameters", "a red\nfox \x1b[31m" + "x" * 500)
    texts.add_text("unrelated", "ignored")
    data = io.BytesIO()
    Image.new("RGB", (40, 30)).save(data, "PNG", pnginfo=texts)
    value = found(upload(client, data.getvalue()))
    assert list(value) == ["comment"]
    assert value["comment"].startswith("a red fox [31mx") and len(value["comment"]) == 200


@real
def test_video_details_are_read_from_the_container(client, tmp_path):
    source = tmp_path / "clip.mov"
    tags = ["location=+10.5000-020.2600/", "title=Test title", "artist=Test Author"]
    tags.append("creation_time=2024-05-17T18:42:10Z")
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x48:d=1"]
    options = [part for tag in tags for part in ("-metadata", tag)]
    subprocess.run([*command, *options, str(source)], check=True)
    details = found(upload(client, source.read_bytes()))
    assert details["title"] == "Test title" and details["author"] == "Test Author"
    assert details["date"] == "2024-05-17 18:42"
    assert details["location"] == "10.50000, -20.26000"


def test_phone_tags_and_empty_dates():
    tags = {
        "com.apple.quicktime.location.ISO6709": "+10.5000-020.2600+012.345/",
        "com.apple.quicktime.make": "Apple",
        "com.apple.quicktime.model": "iPhone 15",
        "creation_time": "1904-01-01T00:00:00Z",
        "encoder": "Lavf",
    }
    assert media_details.from_tags(tags) == [
        {"kind": "location", "value": "10.50000, -20.26000"},
        {"kind": "device", "value": "Apple iPhone 15"},
    ]


@real
def test_pdf_details(client):
    with pymupdf.open() as document:
        document.new_page()
        document.set_metadata(
            {"author": "Test Author", "title": "Draft", "creationDate": "D:20240517184210+01'00'"}
        )
        data = document.tobytes()
    info = upload(client, data)
    assert found(info) == {"author": "Test Author", "date": "2024-05-17 18:42", "title": "Draft"}
    assert "metadata" not in info


@real
def test_unreadable_details_never_block_an_upload(client, monkeypatch):
    def broken(source):
        raise RuntimeError("bad tags")

    monkeypatch.setattr(media_details, "from_image", broken)
    assert upload(client, photo())["details"] == []

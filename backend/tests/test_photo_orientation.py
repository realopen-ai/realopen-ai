import io
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageOps

from app.api import converter as api
from app.services.media import converter

BASE = "/api/studio/converter"


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is unavailable"
)
@pytest.mark.parametrize("source", ["JPEG", "PNG", "WEBP", "TIFF"])
def test_photos_are_turned_upright_exactly_once(tmp_path, monkeypatch, source):
    monkeypatch.setattr(converter, "root", lambda: tmp_path / "sessions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    image = Image.new("RGB", (64, 32), "white")
    image.paste("red", (0, 0, 32, 16))
    image.paste("blue", (32, 16, 64, 32))
    with TestClient(app) as client:
        for orientation in range(1, 9):
            exif = Image.Exif()
            exif[0x0112] = orientation
            data = io.BytesIO()
            image.save(data, source, exif=exif)
            with Image.open(io.BytesIO(data.getvalue())) as photo:
                expected = ImageOps.exif_transpose(photo).convert("RGB")
            upload = client.post(f"{BASE}/upload", files={"file": ("photo", data.getvalue())})
            ident = upload.json()["id"]
            for format in ("png", "jpeg", "webp", "tiff"):
                client.post(f"{BASE}/{ident}/convert", json={"format": format})
                result = client.get(f"{BASE}/{ident}/download").content
                with Image.open(io.BytesIO(result)) as converted:
                    # Viewers would turn the picture again if the tag were still there.
                    assert converted.getexif().get(0x0112, 1) == 1
                    assert converted.size == expected.size, (orientation, format)
                    converted = converted.convert("RGB")
                width, height = expected.size
                for x, y in ((8, 8), (width - 8, 8), (8, height - 8), (width - 8, height - 8)):
                    assert converted.getpixel((x, y)) == pytest.approx(
                        expected.getpixel((x, y)), abs=40
                    ), (orientation, format)
            client.delete(f"{BASE}/{ident}")

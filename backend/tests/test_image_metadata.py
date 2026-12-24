import io
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageCms, PngImagePlugin

from app.api import converter as api
from app.services.media import converter, image_metadata

MARKER = "SecretMarker"
PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def picture(format, mode="RGBA"):
    """A sideways photo with an author and a position, and a color profile."""
    exif = Image.Exif()
    exif[0x013B], exif[0x0112] = MARKER, 6
    exif.get_ifd(0x8825).update({1: "N", 2: (10.0, 30.0, 0.0), 3: "W", 4: (20.0, 0.0, 0.0)})
    image = Image.new("RGBA", (60, 30), (0, 128, 128, 90))
    image.paste((255, 0, 0, 255), (0, 0, 20, 30))
    options = {"exif": exif, "icc_profile": PROFILE}
    if format == "PNG":
        options["pnginfo"] = PngImagePlugin.PngInfo()
        options["pnginfo"].add_text("Comment", MARKER)
        options["pnginfo"].add_itxt("XML:com.adobe.xmp", MARKER)
    if format == "WEBP":
        options.update(xmp=MARKER.encode(), lossless=True, exact=True)
    data = io.BytesIO()
    image.convert(mode).save(data, format, **options)
    assert MARKER.encode() in data.getvalue()
    return data.getvalue()


@pytest.mark.parametrize("format", ["PNG", "WEBP"])
def test_only_the_hidden_information_is_removed(tmp_path, format):
    path = tmp_path / "image"
    before = picture(format)
    path.write_bytes(before)
    image_metadata.strip(path)
    after = path.read_bytes()
    assert MARKER.encode() not in after
    with Image.open(io.BytesIO(before)) as old, Image.open(io.BytesIO(after)) as new:
        assert not new.getexif() and "xmp" not in new.info
        assert new.info["icc_profile"] == PROFILE
        assert new.tobytes() == old.tobytes() and new.mode == "RGBA"
    if format == "WEBP":
        assert int.from_bytes(after[4:8], "little") == len(after) - 8
    # A clean file stays exactly the same, and nothing is left behind.
    image_metadata.strip(path)
    assert path.read_bytes() == after and list(tmp_path.iterdir()) == [path]


def test_other_and_broken_files_are_not_changed(tmp_path):
    path = tmp_path / "image"
    for data in (b"PK\x03\x04 a zip file", b"", picture("PNG")[:200]):
        path.write_bytes(data)
        if data.startswith(b"\x89PNG"):
            with pytest.raises(ValueError):
                image_metadata.strip(path)
        else:
            image_metadata.strip(path)
        assert path.read_bytes() == data and list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is unavailable"
)
@pytest.mark.parametrize("source", ["JPEG", "PNG", "WEBP", "TIFF"])
def test_converted_photos_hold_no_hidden_information(tmp_path, monkeypatch, source):
    monkeypatch.setattr(converter, "root", lambda: tmp_path / "sessions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    data = picture(source, "RGB" if source == "JPEG" else "RGBA")
    with TestClient(app) as client:
        base = "/api/studio/converter"
        ident = client.post(f"{base}/upload", files={"file": ("photo", data)}).json()["id"]
        for format in ("png", "jpeg", "webp", "tiff", "pdf"):
            response = client.post(f"{base}/{ident}/convert", json={"format": format})
            assert '"event": "complete"' in response.text, response.text
            result = client.get(f"{base}/{ident}/download").content
            assert MARKER.encode() not in result, format
            if format != "pdf":
                with Image.open(io.BytesIO(result)) as image:
                    assert 0x8825 not in image.getexif()
                    if source == "JPEG":
                        # Turned upright, since the orientation tag is gone too.
                        # Older FFmpeg versions read that tag only in JPEG photos.
                        assert image.size == (30, 60)

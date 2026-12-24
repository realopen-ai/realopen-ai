"""Colors must survive every way out of a video, as a browser would show them."""

import asyncio
import io
import json
import shutil
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api import converter as converter_api
from app.services.media import converter
from app.services.video import studio

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is unavailable"
)
COLOR = (200, 180, 40)


@pytest.fixture(autouse=True)
def isolated(tmp_path):
    patch = pytest.MonkeyPatch()
    patch.setattr(studio, "root", lambda: tmp_path / "videos")
    patch.setattr(converter, "root", lambda: tmp_path / "conversions")
    yield
    patch.undo()


def clip(path, height, labelled):
    """One color, encoded with the matrix that browsers expect at this height."""
    matrix = "smpte170m" if height < 720 else "bt709"
    name = matrix if labelled else "unknown"
    filters = (
        f"scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p,"
        f"setparams=colorspace={name}:color_primaries={name}:color_trc={name}:range=tv"
    )
    source = f"color=0xC8B428:s={height * 4 // 3 // 2 * 2}x{height}:r=5:d=1,format=gbrp"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-vf", filters]
    subprocess.run([*command, "-preset", "ultrafast", str(path)], check=True)
    return path


def shown(path):
    """The color a browser shows: by the labels, or by the height without any."""
    stream = asyncio.run(converter.probe_colors(path))
    matrix = converter.color_labels(stream)[0]
    command = ["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1"]
    command += ["-vf", f"scale=in_color_matrix={matrix},format=rgb24", "-f", "rawvideo", "pipe:1"]
    return list(subprocess.run(command, check=True, capture_output=True).stdout[3000:3003])


def pixel(data):
    return list(Image.open(io.BytesIO(data)).convert("RGB").getpixel((20, 20)))


@pytest.mark.parametrize("height,labelled", [(360, False), (1080, False), (1080, True)])
def test_edited_videos_and_saved_frames_keep_their_colors(tmp_path, height, labelled):
    source = clip(tmp_path / "source.mp4", height, labelled)
    assert shown(source) == pytest.approx(COLOR, abs=7)
    expected = pytest.approx(shown(source), abs=5)
    saved = asyncio.run(studio.publish(source, name="source"))
    assert pixel(studio.file(saved["id"], "poster.jpg").read_bytes()) == expected
    for format in ("png", "jpeg"):
        assert pixel(asyncio.run(studio.extract_frame(saved["id"], 0.2, format))) == expected
        assert pixel(asyncio.run(studio.extract_frame(saved["id"], 0.999, format))) == expected
    crop = studio.Crop(x=0, y=0, width=0.5, height=0.5)
    for options in ({}, {"scale": "720p"}, {"crop": crop}):
        result = asyncio.run(studio.edit(saved["id"], studio.EditOptions(**options)))
        assert shown(studio.file(result["id"])) == expected, options


@pytest.mark.parametrize("edge", [0, 640])
@pytest.mark.parametrize("height,labelled", [(360, False), (1080, False), (1080, True)])
def test_converted_videos_keep_their_colors(tmp_path, height, labelled, edge):
    source = clip(tmp_path / "source.mp4", height, labelled)
    expected = pytest.approx(shown(source), abs=6)
    app = FastAPI()
    app.include_router(converter_api.router, prefix="/api")
    with TestClient(app) as client:
        base = "/api/studio/converter"
        ident = client.post(f"{base}/upload", files={"file": ("a", source.read_bytes())}).json()[
            "id"
        ]
        for format in ("mp4", "webm", "gif", "png", "jpeg", "webp", "tiff"):
            body = {"format": format, "max_edge": edge}
            events = client.post(f"{base}/{ident}/convert", json=body).text.splitlines()
            assert json.loads(events[-1])["event"] == "complete", events[-1]
            data = client.get(f"{base}/{ident}/download").content
            if format in ("mp4", "webm"):
                (tmp_path / "result").write_bytes(data)
                assert shown(tmp_path / "result") == expected, format
            else:
                assert pixel(data) == expected, format


def test_a_tall_animation_keeps_its_colors_as_a_video(tmp_path):
    data = io.BytesIO()
    frames = [Image.new("RGB", (400, 800), COLOR), Image.new("RGB", (400, 800), (0, 0, 0))]
    frames[0].save(data, "GIF", save_all=True, append_images=frames[1:], duration=500)
    app = FastAPI()
    app.include_router(converter_api.router, prefix="/api")
    with TestClient(app) as client:
        base = "/api/studio/converter"
        ident = client.post(f"{base}/upload", files={"file": ("a", data.getvalue())}).json()["id"]
        client.post(f"{base}/{ident}/convert", json={"format": "mp4"})
        (tmp_path / "result").write_bytes(client.get(f"{base}/{ident}/download").content)
    assert shown(tmp_path / "result") == pytest.approx(COLOR, abs=6)

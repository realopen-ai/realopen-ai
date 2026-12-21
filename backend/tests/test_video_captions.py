"""Real caption mux/burn exports, timeline transforms, and untrusted text boundaries."""

import asyncio
import json
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

from fastapi import FastAPI
import httpx
import numpy as np
import pytest

from app.api import video as api
from app.services.video import captions, studio as video, jobs


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(video, "root", lambda: tmp_path / "videos")
    monkeypatch.setattr(jobs, "root", lambda: tmp_path / "jobs")
    return tmp_path


@pytest.fixture
def clip(isolated):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    source = isolated / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=24:d=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            str(source),
        ],
        check=True,
    )
    return source


def options(mode="soft", **style):
    return captions.Options(
        mode=mode,
        cues=[
            {"id": "one", "start": 0.25, "end": 1.25, "text": "Hello <world> & friends"},
            {"id": "two", "start": 1.5, "end": 2.75, "text": "مرحبا بالعالم"},
        ],
        style=style,
    )


def probe(path):
    return json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
        )
    )["streams"]


def test_imports_plain_srt_vtt_utf16_and_ignores_formatting():
    text = "1\n00:00:01,250 --> 00:00:02,500\n<b>Hello</b> &amp; world\n\n2\n00:00:03,000 --> 00:00:04,000\nمرحبا\n"
    for data in [text.encode(), text.encode("utf-16")]:
        cues = captions.import_cues(data)
        assert cues[0]["text"] == "Hello & world" and cues[0]["start"] == 1.25
        assert cues[1]["text"] == "مرحبا"
    vtt = b"WEBVTT\n\nNOTE ignored\nnot a cue\n\nintro\n00:01.250 --> 00:02.500 align:middle position:50%\n<v Bob>Hello</v>\n"
    assert captions.import_cues(vtt)[0]["text"] == "Hello"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not subtitles",
        b"\xffbroken",
        b"x" * (captions.MAX_IMPORT + 1),
        b"1\n00:00:03,000 --> 00:00:02,000\nNo",
        b"1\n00:31:00,000 --> 00:31:01,000\nLong",
        b"1\n00:00:00,000 --> 00:00:02,000\nOne\n\n2\n00:00:01,000 --> 00:00:03,000\nOverlap",
    ],
)
def test_invalid_caption_imports_rejected(data):
    with pytest.raises(ValueError):
        captions.import_cues(data)


@pytest.mark.parametrize(
    "style",
    [
        {"font": "../../file"},
        {"size": 10000},
        {"size": True},
        {"color": "#ffffff,Outline=9"},
        {"position": "unknown"},
    ],
)
def test_style_values_cannot_inject_ass_or_filter_arguments(style):
    with pytest.raises(ValueError):
        captions.Style(**style)


def test_clip_and_speed_shift_cues_without_mutating_source():
    source = options()
    transformed = captions.transform(source, 3, 0.5, 2.5, 2)
    assert [(c["start"], c["end"]) for c in transformed] == [(0, 0.375), (0.5, 1)]
    assert source.cues[0].start == 0.25
    with pytest.raises(ValueError):
        captions.transform(source, 3, 2.8, 3)
    with pytest.raises(ValueError):
        captions.transform(source, 1)


def test_ass_output_treats_control_syntax_as_text(tmp_path):
    path = tmp_path / "captions.ass"
    cues = [{"start": 0, "end": 1, "text": "{\\p1}m 0 0 l 999 999{\\p0}\n[Fonts]\nfontname:evil"}]
    captions.write_ass(path, cues, captions.Style(color="#ff0000", position="top"), 16 / 9)
    content = path.read_text()
    assert "{\\p1}" not in content and "｛＼p1｝" in content
    assert content.count("\nDialogue:") == 1 and "\\N[Fonts]\\N" in content
    assert "&H000000ff" in content


@pytest.mark.asyncio
async def test_real_soft_subtitles_follow_trim_speed_and_keep_audio(clip):
    before = clip.read_bytes()
    source = await video.publish(clip)
    result = await video.edit(
        source["id"], video.EditOptions(start=0.5, end=2.5, speed=2, captions=options())
    )
    streams = probe(video.file(result["id"]))
    assert any(s["codec_name"] == "mov_text" for s in streams)
    assert any(s["codec_type"] == "audio" for s in streams)
    assert abs(result["duration"] - 1) < 0.1
    subtitle = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(video.file(result["id"])),
            "-map",
            "0:s:0",
            "-f",
            "srt",
            "pipe:1",
        ]
    )
    cues = captions.import_cues(subtitle)
    assert [(c["start"], c["end"]) for c in cues] == [(0, 0.375), (0.5, 1)]
    assert cues[0]["text"] == "Hello <world> & friends" and cues[1]["text"] == "مرحبا بالعالم"
    assert result["recipe"]["captions"]["cues"][1]["start"] == 0.5
    assert clip.read_bytes() == before and video.file(source["id"]).read_bytes() == before


@pytest.mark.asyncio
async def test_real_burned_caption_style_changes_pixels_without_subtitle_track(clip):
    if not captions.executable("burn"):
        pytest.skip("No libass-enabled FFmpeg available")
    source = await video.publish(clip)
    result = await video.edit(
        source["id"],
        video.EditOptions(captions=options("burn", color="#ff0000", size=72, position="top")),
    )
    streams = probe(video.file(result["id"]))
    assert not any(s["codec_type"] == "subtitle" for s in streams)
    assert result["audio"] and video.file(source["id"]).read_bytes() == clip.read_bytes()
    rgb = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            "0.75",
            "-i",
            str(video.file(result["id"])),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
    )
    pixels = np.frombuffer(rgb, dtype=np.uint8).reshape(180, 320, 3).astype(float)
    red = (
        (pixels[:, :, 0] > 120)
        & (pixels[:, :, 0] > pixels[:, :, 1] * 1.5)
        & (pixels[:, :, 0] > pixels[:, :, 2] * 1.5)
    )
    assert red[:90].sum() > 20 and red[90:].sum() == 0


@pytest.mark.asyncio
async def test_soft_subtitles_use_correct_input_with_replacement_audio(clip, isolated, monkeypatch):
    replacement = isolated / "replacement.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:duration=1",
            str(replacement),
        ],
        check=True,
    )
    monkeypatch.setattr(video.studio_audio, "read", lambda ident: replacement.read_bytes())
    source = await video.publish(clip)
    result = await video.edit(
        source["id"], video.EditOptions(audio="replace", audio_clip_id=uuid4(), captions=options())
    )
    streams = probe(video.file(result["id"]))
    assert any(s["codec_type"] == "audio" for s in streams)
    assert any(s["codec_name"] == "mov_text" for s in streams)
    assert abs(result["duration"] - 3) < 0.1


@pytest.mark.asyncio
async def test_caption_job_cancel_cleans_staging_after_encoder_stops(clip, monkeypatch):
    source = await video.publish(clip)
    started = asyncio.Event()
    cleaned = []
    staged = []

    async def run(*args, **kwargs):
        path = Path(kwargs["cwd"]) / "captions.srt"
        assert path.is_file()
        staged.append(path)
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            assert path.is_file()
            cleaned.append(True)

    monkeypatch.setattr(video.media_ffmpeg, "run", run)
    job = jobs.create(
        "edit", {"source_id": source["id"], "options": {"captions": options().model_dump()}}
    )
    await started.wait()
    await jobs.cancel(job["id"])
    assert cleaned and not staged[0].exists()
    assert jobs.read(job["id"])["state"] == "cancelled"
    assert video.file(source["id"]).is_file()


@pytest.mark.asyncio
async def test_caption_import_and_export_api_boundaries(clip):
    source = await video.publish(clip)
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        imported = await client.post(
            "/api/studio/video/subtitles/import",
            files={"file": ("subs.srt", b"1\n00:00:00,100 --> 00:00:00,900\nHi", "text/plain")},
        )
        assert imported.status_code == 200
        cues = imported.json()["cues"]
        response = await client.post(
            "/api/studio/video/edit",
            json={
                "source_id": source["id"],
                "options": {"captions": {"mode": "soft", "cues": cues}},
            },
        )
        assert response.status_code == 202
        ident = response.json()["id"]
        task = jobs._tasks.get(ident)
        if task:
            await task
        assert jobs.read(ident)["state"] == "completed"
        assert jobs.read(ident)["parameters"]["options"]["captions"]["cues"] == cues
        wrong = await client.post(
            "/api/studio/video/edit",
            json={
                "source_id": source["id"],
                "options": {"captions": {"mode": "soft", "cues": [{**cues[0], "end": 4}]}},
            },
        )
        assert wrong.status_code == 422
        too_big = await client.post(
            "/api/studio/video/subtitles/import", content=b"x" * (2 * 1024**2 + 1)
        )
        assert too_big.status_code == 413
        assert (
            await client.post("/api/studio/video/edit", content=b"x" * (8 * 1024**2 + 1))
        ).status_code == 413
        assert (
            await client.post(
                "/api/studio/video/subtitles/import",
                files={"file": ("evil.ass", b"script", "text/plain")},
            )
        ).status_code == 422

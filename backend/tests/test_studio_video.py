"""Real media checks for non-destructive editing and durable queue lifecycle."""

import asyncio
import base64
import io
import shutil
import subprocess
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from filelock import FileLock, Timeout
from PIL import Image, ImageStat
from pydantic import ValidationError
from app.api import video as api
from app.services.media import converter as media_converter, ffmpeg as media_ffmpeg
from app.services.video import (
    studio as video,
    jobs as jobs,
    runtime as runtime,
)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(video, "root", lambda: tmp_path / "videos")
    monkeypatch.setattr(jobs, "root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(media_converter, "root", lambda: tmp_path / "conversions")
    return tmp_path


@pytest.fixture
def clip(isolated):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg is unavailable")
    target = isolated / "input.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=24:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            str(target),
        ],
        check=True,
    )
    return target


def client():
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    return TestClient(app)


@pytest.fixture
def noisy(isolated):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg is unavailable")
    target = isolated / "noisy.mp4"
    source = "color=gray:s=320x192:r=24:d=1,drawbox=x=160:w=160:h=192:color=0x505050:t=fill"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i"]
    command += [f"{source},noise=alls=20:allf=t", "-c:v", "libx264", "-crf", "8"]
    subprocess.run([*command, "-pix_fmt", "yuv420p", str(target)], check=True)
    return target


def _noise_and_edge(data):
    """How much a flat area varies, and the contrast around the vertical edge."""
    image = Image.open(io.BytesIO(data)).convert("L")
    flat = ImageStat.Stat(image.crop((20, 20, 140, 170))).stddev[0]
    columns = image.crop((150, 0, 170, 192)).resize((20, 1), Image.Resampling.BOX)
    levels = list(columns.tobytes())
    return flat, max(levels) - min(levels)


@pytest.mark.asyncio
async def test_noise_reduction_and_sharpening(noisy):
    asset = await video.publish(noisy)
    measured = {}
    for name, choice in {
        "none": {},
        "light": {"denoise": "light"},
        "strong": {"denoise": "strong"},
        "sharp": {"sharpen": "strong"},
    }.items():
        preview = await video.clean_up_preview(asset["id"], 0.9, **choice)
        result = await video.edit(asset["id"], video.EditOptions(**choice))
        assert result["recipe"].get("denoise") == choice.get("denoise", "off")
        exported = await video.extract_frame(result["id"], 0.9, "png")
        measured[name] = _noise_and_edge(preview), _noise_and_edge(exported)
    for source in (0, 1):  # the preview, then the export
        noise = {name: values[source][0] for name, values in measured.items()}
        assert noise["strong"] < noise["light"] < 0.9 * noise["none"]
        assert measured["sharp"][source][1] > measured["none"][source][1] + 3


def test_clean_up_preview_endpoint(noisy):
    asset = asyncio.run(video.publish(noisy))
    url = f"/api/studio/video/assets/{asset['id']}/clean-up"
    with client() as api_client:
        for time in (0, 0.5, asset["duration"]):
            reply = api_client.get(url, params={"time": time, "sharpen": "light"})
            assert reply.status_code == 200 and reply.content.startswith(b"\xff\xd8")
        assert api_client.get(url, params={"time": 9}).status_code == 422
        assert api_client.get(url, params={"denoise": "extreme"}).status_code == 422
        assert api_client.get(url.replace(asset["id"], str(uuid4()))).status_code == 422


@pytest.mark.parametrize(
    "options",
    [
        {"start": 2, "end": 1},
        {"start": float("nan")},
        {"end": float("inf")},
        {"speed": 3},
        {"crop": {"x": 0.8, "y": 0, "width": 0.5, "height": 1}},
        {"crop": {"x": 0, "y": 0, "width": 0, "height": 1}},
        {"audio": "replace"},
        {"audio": "keep", "audio_clip_id": str(uuid4())},
        {"audio": "replace", "audio_clip_id": str(uuid4()), "audio_upload_id": str(uuid4())},
        {"scale": "480p"},
        {"color": {"brightness": 0.2}},
        {"color": {"saturation": float("nan")}},
        {"color": {"hue": 1}},
    ],
)
def test_recipe_rejects_invalid_values(options):
    with pytest.raises(ValidationError):
        video.EditOptions(**options)


@pytest.mark.asyncio
async def test_real_trim_crop_speed_audio_and_original_preserved(clip):
    original = clip.read_bytes()
    saved = await video.publish(clip, name="source")
    options = video.EditOptions(
        start=0.5, end=1.5, crop=video.Crop(x=0.25, y=0.25, width=0.5, height=0.5), speed=2
    )
    result = await video.edit(saved["id"], options)
    assert result["id"] != saved["id"]
    assert (result["width"], result["height"]) == (80, 48)
    assert abs(result["duration"] - 0.5) < 0.15 and result["audio"]
    assert video.file(saved["id"]).read_bytes() == original
    assert result["recipe"]["source_id"] == saved["id"]
    import numpy as np

    decoded = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(video.file(result["id"])),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "s16le",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    ).stdout
    samples = np.frombuffer(decoded, dtype="<i2").astype(float)
    peak = np.fft.rfftfreq(len(samples), 1 / 8000)[np.argmax(abs(np.fft.rfft(samples)))]
    assert 425 < peak < 455  # A resampling-based speed change would double the pitch.

    mute = await video.edit(saved["id"], video.EditOptions(audio="mute", speed=0.5))
    assert not mute["audio"] and abs(mute["duration"] - 4) < 0.15
    assert len(video.history()["items"]) == 3


def one_pixel(path):
    command = ["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1"]
    command += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    return list(subprocess.run(command, check=True, capture_output=True).stdout[3000:3003])


def css_filters(rgb, brightness, contrast, saturation):
    """The filter functions as the CSS specification defines them."""
    values = [min(1, value / 255 * brightness) for value in rgb]
    values = [min(1, max(0, (value - 0.5) * contrast + 0.5)) for value in values]
    grey = 0.213 * values[0] + 0.715 * values[1] + 0.072 * values[2]
    return [min(1, max(0, grey + (v - grey) * saturation)) * 255 for v in values]


@pytest.mark.asyncio
@pytest.mark.parametrize("matrix", ["bt709", "smpte170m", None])
@pytest.mark.parametrize(
    "color", [(1.3, 1, 1), (0.7, 1, 1), (1, 1.4, 1), (1, 1, 0), (1, 1, 1.6), (1.2, 0.8, 1.3)]
)
async def test_exported_colors_match_the_preview(isolated, color, matrix):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg is unavailable")
    source = isolated / "source.mp4"
    # Browsers read a small video without a label as smpte170m.
    labels = f"colorspace={matrix or 'unknown'}:range=tv"
    convert = f"scale=out_color_matrix={matrix or 'smpte170m'}:out_range=tv,format=yuv420p,setparams={labels}"
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=0xAA643C:s=64x48:r=10:d=1,format=gbrp",
    ]
    subprocess.run([*command, "-vf", convert, str(source)], check=True)
    saved = await video.publish(source, name="source")
    names = ("brightness", "contrast", "saturation")
    options = video.EditOptions(color=dict(zip(names, color)))
    result = await video.edit(saved["id"], options)
    assert result["recipe"]["color"] == dict(zip(names, color))
    exported = await media_converter.probe_colors(video.file(result["id"]))
    assert media_converter.color_labels(exported) == (matrix or "smpte170m",) * 3
    assert "unknown" not in exported.values() and len(exported) == 6
    # Encoders differ slightly between FFmpeg versions, so the source is measured too.
    before = one_pixel(source)
    assert before == pytest.approx([170, 100, 60], abs=8)
    assert one_pixel(video.file(result["id"])) == pytest.approx(css_filters(before, *color), abs=5)


def test_neutral_colors_add_no_conversion():
    assert video.Color().filters(("bt709", "bt709", "bt709")) == []


@pytest.mark.parametrize(
    "stream,labels",
    [
        ({"height": 480}, ("smpte170m", "smpte170m", "smpte170m")),
        ({"height": 1080, "color_space": "unknown"}, ("bt709", "bt709", "bt709")),
        ({"height": 480, "color_space": "bt709"}, ("bt709", "bt709", "bt709")),
        ({"height": 576, "color_space": "bt470bg"}, ("bt470bg", "bt470bg", "smpte170m")),
        (
            {"height": 2160, "color_space": "bt2020nc", "color_transfer": "arib-std-b67"},
            ("bt2020nc", "bt2020", "arib-std-b67"),
        ),
        (
            {"height": 1080, "color_space": "bt709", "color_primaries": "smpte432"},
            ("bt709", "smpte432", "bt709"),
        ),
    ],
)
def test_color_labels_are_kept_and_completed(stream, labels):
    assert media_converter.color_labels(stream) == labels


@pytest.mark.asyncio
async def test_replacement_audio_padding_and_current_frame(clip, isolated, monkeypatch):
    saved = await video.publish(clip)
    audio = isolated / "short.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:duration=0.2",
            str(audio),
        ],
        check=True,
    )
    monkeypatch.setattr(video.studio_audio, "read", lambda _: audio.read_bytes())
    result = await video.edit(
        saved["id"], video.EditOptions(audio="replace", audio_clip_id=uuid4(), speed=0.5)
    )
    assert result["audio"] and abs(result["duration"] - 4) < 0.15
    data = await video.extract_frame(result["id"], 1, "png")
    assert Image.open(io.BytesIO(data)).size == (160, 96)
    assert (await video.extract_frame(result["id"], 2, "jpeg")).startswith(b"\xff\xd8")
    assert (await video.extract_frame(result["id"], result["duration"] - 0.001, "png")).startswith(
        b"\x89PNG"
    )
    for position in [-1, 4, float("nan")]:
        with pytest.raises(ValueError):
            await video.extract_frame(result["id"], position)
    with pytest.raises(ValueError):
        await video.edit(saved["id"], video.EditOptions(start=3))


@pytest.mark.asyncio
async def test_rotated_input_exports_correct_crop(clip, isolated):
    rotated = isolated / "rotated.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(clip),
            "-c",
            "copy",
            "-metadata:s:v:0",
            "rotate=90",
            str(rotated),
        ],
        check=True,
    )
    # Newer FFmpeg builds use an input display-rotation override instead of metadata.
    inspected = await media_converter.probe(rotated, oriented=True)
    if inspected["width"] == 160:
        rotated.unlink()
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-display_rotation",
                "90",
                "-i",
                str(clip),
                "-c",
                "copy",
                str(rotated),
            ],
            check=True,
        )
    saved = await video.publish(rotated)
    assert (saved["width"], saved["height"]) == (96, 160)
    result = await video.edit(
        saved["id"], video.EditOptions(crop=video.Crop(x=0, y=0, width=0.5, height=0.5))
    )
    assert (result["width"], result["height"]) == (48, 80)


def test_upload_preview_range_download_and_delete(clip):
    with client() as c:
        response = c.post(
            "/api/studio/video/upload",
            files={"file": ("../../clip.mp4", clip.read_bytes(), "text/html")},
        )
        assert response.status_code == 200, response.text
        asset = response.json()
        assert asset["media_type"] == "video/mp4"
        assert asset["name"] == "clip.mp4"
        assert c.get(asset["thumbnail_url"]).headers["content-type"] == "image/jpeg"
        preview = c.get(asset["media_url"], headers={"Range": "bytes=0-15"})
        assert preview.status_code == 206 and len(preview.content) == 16
        assert preview.headers["x-content-type-options"] == "nosniff"
        assert (
            c.get(asset["media_url"] + "?download=true")
            .headers["content-disposition"]
            .startswith("attachment")
        )
        assert c.delete(f"/api/studio/video/assets/{asset['id']}").status_code == 204
        assert c.get(asset["media_url"]).status_code == 404
        assert (
            c.post(
                "/api/studio/video/upload", files={"file": ("bad.mp4", b"not-video", "video/mp4")}
            ).status_code
            == 422
        )
        assert (
            c.post("/api/studio/video/upload", headers={"content-length": str(1024**3)}).status_code
            == 413
        )


def test_asset_metadata_symlinks_and_uuid_boundaries(isolated):
    with pytest.raises(ValueError):
        video.folder("../secret")
    ident = str(uuid4())
    video.root().mkdir()
    outside = isolated / "outside"
    outside.mkdir()
    (video.root() / ident).symlink_to(outside)
    with pytest.raises(ValueError):
        video.file(ident)
    assert video.history() == {"items": [], "more": False}


@pytest.mark.asyncio
async def test_durable_edit_job_success_and_recovery(clip):
    source = await video.publish(clip)
    record = jobs.create("edit", {"source_id": source["id"], "options": {"audio": "mute"}})
    await jobs._tasks[record["id"]]
    result = jobs.read(record["id"])
    assert result["state"] == "completed" and not result["result"]["audio"]
    result.update(id=str(uuid4()), state="running", result=None)
    jobs.folder(result["id"]).mkdir()
    jobs.write(result)
    assert next(r for r in jobs.history() if r["id"] == result["id"])["state"] == "failed"


@pytest.mark.asyncio
async def test_cancel_cleans_worker_before_releasing_job_lock(isolated, monkeypatch):
    entered = asyncio.Event()
    cleaned = asyncio.Event()

    async def blocked(*args, **kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.02)
            cleaned.set()

    monkeypatch.setattr(video, "edit", blocked)
    record = jobs.create("edit", {"source_id": str(uuid4()), "options": {}})
    await entered.wait()
    assert jobs.history()[0]["state"] == "running"
    await jobs.cancel(record["id"])
    assert cleaned.is_set() and jobs.read(record["id"])["state"] == "cancelled"
    lock = FileLock(jobs.folder(record["id"]) / ".active", timeout=0)
    lock.acquire()
    lock.release()


@pytest.mark.asyncio
async def test_immediate_cancel_and_failure_are_terminal(isolated, monkeypatch):
    async def wait(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(video, "edit", wait)
    record = jobs.create("edit", {"source_id": str(uuid4()), "options": {}})
    await asyncio.wait_for(jobs.cancel(record["id"]), 2)
    assert jobs.read(record["id"])["state"] == "cancelled"

    async def fail(*args, **kwargs):
        raise RuntimeError("An authored failure")

    monkeypatch.setattr(video, "edit", fail)
    record = jobs.create("edit", {"source_id": str(uuid4()), "options": {}})
    await jobs._tasks[record["id"]]
    assert jobs.read(record["id"])["message"] == "An authored failure"


@pytest.mark.asyncio
async def test_generation_publishes_only_720p_and_keeps_recipe(clip, isolated, monkeypatch):
    output = isolated / "720.mp4"
    await media_ffmpeg.run(
        ["-i", str(clip), "-vf", "scale=1152:720", "-frames:v", "25", "-an", str(output)]
    )
    image = io.BytesIO()
    Image.new("RGB", (768, 480)).save(image, "PNG")

    async def events(operation, **payload):
        assert operation == "generate" and payload["seconds"] == 1 and payload["image"]
        yield {"event": "progress", "message": "Sampling", "step": 1, "steps": 8}
        yield {"event": "done", "video": base64.b64encode(output.read_bytes()).decode()}

    monkeypatch.setattr(runtime, "events", events)
    record = jobs.create(
        "generate", {"prompt": "A small motion", "seconds": 1, "seed": 42}, image.getvalue()
    )
    await jobs._tasks[record["id"]]
    result = jobs.read(record["id"])
    assert result["state"] == "completed", result
    assert result["result"]["width"] == 1152 and result["result"]["height"] == 720
    assert result["result"]["recipe"]["steps"] == 8
    assert result["result"]["recipe"]["upscaler"] == "lanczos"
    assert video.file(result["result"]["id"], "source.png").read_bytes() == image.getvalue()
    assert not (jobs.folder(record["id"]) / "source.png").exists()


@pytest.mark.asyncio
async def test_runtime_serialization_cancellation_waits_for_cleanup(isolated, monkeypatch):
    monkeypatch.setattr(runtime.settings, "HARDWARE_PROFILE", "apple_medium")
    active = 0
    peak = 0
    cleaned = asyncio.Event()
    monkeypatch.setattr(runtime, "eligible", lambda *args: True)
    monkeypatch.setattr(runtime, "installed", lambda *args: True)

    async def lock():
        while True:
            item = FileLock(isolated / "hardware.lock", timeout=0)
            try:
                item.acquire()
                return item
            except Timeout:
                await asyncio.sleep(0.01)

    monkeypatch.setattr(runtime.diffusion, "_lock", lock)

    async def process(*args, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            yield {"event": "status", "message": "running"}
            await asyncio.sleep(0.08)
            yield {"event": "done", "video": "test"}
        finally:
            await asyncio.sleep(0.02)
            active -= 1
            cleaned.set()

    monkeypatch.setattr(runtime.diffusion, "_process", process)

    async def consume():
        async for _ in runtime.local_events("generate"):
            pass

    await asyncio.gather(consume(), consume())
    assert peak == 1 and active == 0 and cleaned.is_set()


def test_request_validation_readiness_and_missing_assets(isolated, monkeypatch):
    async def status():
        return {"eligible": False, "installed": False}

    monkeypatch.setattr(runtime, "status", status)
    with client() as c:
        assert (
            c.post(
                "/api/studio/video/generate", json={"prompt": "hi", "image": "a", "seconds": 31}
            ).status_code
            == 422
        )
        assert (
            c.post("/api/studio/video/generate", json={"prompt": "hi", "image": "a"}).status_code
            == 409
        )
        assert c.get(f"/api/studio/video/assets/{uuid4()}").status_code == 404
        assert c.get("/api/studio/video/assets?offset=-1").status_code == 422
        assert c.post(f"/api/studio/video/jobs/{uuid4()}/cancel").status_code == 404
        assert c.get("/api/studio/video/config").json()["eligible"] is False
        assert (
            c.post("/api/studio/video/generate", headers={"content-length": "70000000"}).status_code
            == 413
        )


@pytest.mark.asyncio
async def test_shutdown_before_first_worker_turn_releases_lock(isolated, monkeypatch):
    async def blocked(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(video, "edit", blocked)
    record = jobs.create("edit", {"source_id": str(uuid4()), "options": {}})
    await asyncio.wait_for(jobs.shutdown(), 2)
    assert jobs.read(record["id"])["state"] == "cancelled"
    lock = FileLock(jobs.folder(record["id"]) / ".active", timeout=0)
    lock.acquire()
    lock.release()


@pytest.mark.asyncio
async def test_subprocess_group_cancellation_kills_encoder_children(isolated, monkeypatch):
    import os
    import signal
    import sys
    from contextlib import aclosing
    from app.services.images import diffusion

    monkeypatch.setattr(type(diffusion.settings), "get_data_dir", lambda self: isolated)
    monkeypatch.setattr(diffusion, "ensure_hf_env", lambda: isolated / "hf")
    marker = isolated / "child.pid"
    code = "import subprocess,time,sys; from pathlib import Path; child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); Path(sys.argv[1]).write_text(str(child.pid)); print('{\"event\":\"ready\"}',flush=True); time.sleep(60)"

    async def consume():
        async with aclosing(
            diffusion._process(
                [sys.executable, "-c", code, str(marker)], process_group=True, label="Video"
            )
        ) as stream:
            async for _ in stream:
                await asyncio.Event().wait()

    task = asyncio.create_task(consume())
    try:
        async with asyncio.timeout(3):
            while not marker.exists():
                await asyncio.sleep(0.02)
        child = int(marker.read_text())
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        async with asyncio.timeout(3):
            while True:
                result = subprocess.run(
                    ["ps", "-p", str(child), "-o", "stat="], capture_output=True, text=True
                )
                if result.returncode or result.stdout.strip().startswith("Z"):
                    break
                await asyncio.sleep(0.02)
    finally:
        if marker.exists():
            try:
                os.kill(int(marker.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        if not task.done():
            task.cancel()


def test_production_progress_protocol_does_not_disappear_in_redirected_stdout(monkeypatch):
    import contextlib
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "studio_video_worker", runtime.HERE / "inference/worker.py"
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    output = io.StringIO()
    monkeypatch.setattr(worker, "OUTPUT", output)
    with contextlib.redirect_stdout(worker.Progress()):
        print("T5 block 1/24")
        print("Video continuation step 3/8")
        print("VAE: loading only decoder")
    import json

    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [event["stage"] for event in events] == ["text", "sampling", "decode"]
    assert events[1]["step"] == 3 and events[1]["steps"] == 8


@pytest.mark.asyncio
async def test_module_installer_emits_shared_setup_event_contract(monkeypatch):
    monkeypatch.setattr(runtime.settings, "HARDWARE_PROFILE", "apple_medium")

    async def events(operation, **kwargs):
        assert operation == "install"
        yield {"event": "status", "message": "Preparing"}
        yield {"event": "done"}

    monkeypatch.setattr(runtime, "events", events)
    result = [event async for event in runtime.install_events(index_offset=4, total_models=5)]
    assert [event["event"] for event in result] == ["pull_start", "pull_status", "pull_done"]
    assert all(event["index"] == 4 and event["total_models"] == 5 for event in result)
    assert all(event["provider"] == "ltx" and event["kind"] == "video_model" for event in result)

    async def failure(operation, **kwargs):
        raise RuntimeError("Install failed")
        yield

    monkeypatch.setattr(runtime, "events", failure)
    result = [event async for event in runtime.install_events()]
    assert result[-1]["event"] == "pull_error"


@pytest.mark.asyncio
async def test_host_bridge_forwards_profile_and_canonical_payload(monkeypatch):
    import httpx

    original = httpx.AsyncClient
    seen = []

    def respond(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"eligible": True, "installed": True})
        return httpx.Response(
            200, text='{"event":"status","message":"Ready"}\n{"event":"done","video":"data"}\n'
        )

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        runtime.httpx, "AsyncClient", lambda **kwargs: original(transport=transport, **kwargs)
    )
    monkeypatch.setattr(runtime.diffusion, "host_url", lambda: "http://runtime.example")
    monkeypatch.setattr(runtime.settings, "HARDWARE_PROFILE", "apple_medium")
    report = await runtime.status()
    assert report["eligible"] and report["installed"]
    assert seen[0].url.params["profile"] == "apple_medium"
    result = [
        event
        async for event in runtime.events(
            "generate", image="image", prompt="motion", seconds=1, seed=42
        )
    ]
    assert result[-1]["event"] == "done"
    import json

    assert json.loads(seen[-1].content)["profile"] == "apple_medium"


def test_installed_requires_pinned_runtime_and_all_weight_files(isolated, monkeypatch):
    import json

    monkeypatch.setattr(runtime, "root", lambda: isolated / "runtime")
    root = runtime.root()
    (root / "runtime/bin").mkdir(parents=True)
    (root / "runtime/bin/python").touch()
    (root / ".runtime-ready").write_text(runtime.REQUIREMENTS.read_text())
    names = [
        "ltxv-2b-0.9.8-distilled.safetensors",
        "text_encoder/config.json",
        "tokenizer/spiece.model",
        "text_encoder/model-00001-of-00002.safetensors",
    ]
    for name in names:
        path = root / "models" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test")
    manifest = {"revision": runtime.REVISION, "files": {name: 4 for name in names}}
    (root / "installed.json").write_text(json.dumps(manifest))
    assert runtime.installed()
    (root / "models" / names[-1]).write_bytes(b"truncated")
    assert not runtime.installed()
    (root / "models" / names[-1]).write_bytes(b"test")
    (root / ".runtime-ready").write_text("different dependencies")
    assert not runtime.installed()


def test_weight_reuse_verifies_hash_before_linking(isolated, monkeypatch):
    import hashlib
    import importlib.util
    import json
    import sys
    from types import SimpleNamespace

    spec = importlib.util.spec_from_file_location(
        "studio_video_installer", runtime.HERE / "inference/worker.py"
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    source = isolated / "reuse/models"
    source.mkdir(parents=True)
    checkpoint = source / worker.CHECKPOINT
    checkpoint.write_bytes(b"verified checkpoint")
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    artifact = SimpleNamespace(
        rfilename=worker.CHECKPOINT,
        size=checkpoint.stat().st_size,
        lfs=SimpleNamespace(sha256=digest),
    )

    class Api:
        def __init__(self, token):
            assert token is False

        def model_info(self, model, revision, files_metadata):
            assert revision == worker.REVISION
            return SimpleNamespace(siblings=[artifact])

    def download(model, name, *, revision, local_dir, token):
        assert token is False and revision == worker.REVISION
        path = local_dir / name
        assert path.read_bytes() == checkpoint.read_bytes()
        return path

    monkeypatch.setitem(
        sys.modules, "huggingface_hub", SimpleNamespace(HfApi=Api, hf_hub_download=download)
    )
    root = isolated / "managed"
    root.mkdir()
    worker.prepare(root, source.parent)
    assert (root / "models" / worker.CHECKPOINT).stat().st_ino == checkpoint.stat().st_ino
    assert json.loads((root / "installed.json").read_text())["revision"] == worker.REVISION


def test_video_module_models_are_not_offered_to_chat_tasks():
    from app.config import Settings

    local_settings = Settings(HARDWARE_PROFILE="apple_medium")
    local_settings._enabled_modules_set = {"video_generation"}
    module = local_settings.get_modules()["video_generation"]
    assert module.get_models_for_profile("apple_medium")[0].id == runtime.MODEL
    assert runtime.MODEL not in {item["id"] for item in local_settings.get_available_models()}

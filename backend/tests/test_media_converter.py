"""Exercise real FFmpeg image, audio, video, GIF conversion and upload boundaries."""

import asyncio
import io
import json
import re
import shutil
import subprocess
import time
import wave
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter
from app.api import audio_enhancement, converter as api, transcription, video
from app.services.media import converter as media, ffmpeg as media_ffmpeg


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "root", lambda: tmp_path / "conversions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    return TestClient(app)


def png():
    data = io.BytesIO()
    Image.new("RGBA", (32, 24), (255, 0, 0, 128)).save(data, "PNG")
    return data.getvalue()


def wav():
    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(24000)
        output.writeframes(b"\0\0" * 2400)
    return data.getvalue()


def upload(client, data, name="misleading.exe"):
    response = client.post(
        "/api/studio/converter/upload", files={"file": (name, data, "application/octet-stream")}
    )
    assert response.status_code == 200, response.text
    return response.json()


def convert(client, source, format, **options):
    response = client.post(
        f"/api/studio/converter/{source['id']}/convert", json={"format": format, **options}
    )
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["event"] == "complete", events
    result = events[-1]["result"]
    response = client.get(result["download_url"])
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment")
    preview = client.get(result["download_url"] + "?preview=true", headers={"Range": "bytes=0-15"})
    assert preview.status_code == 206
    assert preview.headers["content-disposition"].startswith("inline")
    assert preview.headers["x-content-type-options"] == "nosniff"
    assert preview.content == response.content[:16]
    assert preview.headers["content-type"] == response.headers["content-type"]
    return result, response.content


real = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg tools not installed"
)


@real
@pytest.mark.parametrize("format", ["png", "jpeg", "webp", "tiff"])
def test_real_image_formats_and_transparency(client, format):
    if not next(row for row in media.config()["formats"] if row["id"] == format)["available"]:
        pytest.skip("Installed FFmpeg lacks this encoder")
    info = upload(client, png(), "../../private/image.png")
    assert info["kind"] == "image" and info["name"] == "image.png"
    assert info["width"] == 32 and info["height"] == 24
    result, data = convert(client, info, format)
    assert result["size"] == len(data)
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (32, 24)
        if format in ("png", "webp", "tiff"):
            assert image.convert("RGBA").getpixel((0, 0))[3] < 255
    assert (media.folder(info["id"]) / "source").read_bytes() == png()
    assert not (media.folder(info["id"]) / "output.tmp").exists()
    assert client.delete(f"/api/studio/converter/{info['id']}").status_code == 204
    assert client.get(result["download_url"]).status_code == 404


@real
@pytest.mark.parametrize("format", ["wav", "mp3", "flac", "ogg"])
def test_real_audio_formats(client, format):
    if not next(row for row in media.config()["formats"] if row["id"] == format)["available"]:
        pytest.skip("Installed FFmpeg lacks this encoder")
    info = upload(client, wav())
    assert info["kind"] == "audio" and info["audio"]
    _, data = convert(client, info, format)
    assert len(data) > 0


@real
def test_real_video_animation_and_audio_extraction(client, tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=64x48:rate=8:duration=0.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        check=True,
        capture_output=True,
    )
    info = upload(client, source.read_bytes())
    assert info["kind"] == "video" and info["audio"]
    for format in ("mp4", "webm", "gif", "png", "webp", "mp3"):
        _, data = convert(client, info, format, max_edge=640)
        if format == "gif":
            with Image.open(io.BytesIO(data)) as image:
                assert image.n_frames > 1
            animation = upload(client, data, "animation.gif")
            assert animation["kind"] == "animation"
            convert(client, animation, "mp4")


@real
def test_upload_rejects_playlists_empty_files_oversize_and_paths(client, monkeypatch):
    for data in (b"", b"not media", b"#EXTM3U\nfile:///etc/passwd\n"):
        assert (
            client.post("/api/studio/converter/upload", files={"file": ("x", data)}).status_code
            == 422
        )
    monkeypatch.setattr(media, "MAX_UPLOAD", 4)
    response = client.post("/api/studio/converter/upload", files={"file": ("x", png())})
    assert response.status_code == 422
    assert not list(media.root().iterdir())
    assert client.get("/api/studio/converter/../../etc/passwd/download").status_code != 200
    assert (
        client.post("/api/studio/converter/not-uuid/convert", json={"format": "mp3"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/studio/converter/00000000-0000-0000-0000-000000000000/convert",
            json={"format": "mp3", "max_edge": "0;evil"},
        ).status_code
        == 422
    )


@real
def test_incompatible_formats_expiry_and_metadata_cleanup(client):
    info = upload(client, wav())
    response = client.post(f"/api/studio/converter/{info['id']}/convert", json={"format": "png"})
    assert json.loads(response.text.splitlines()[-1])["event"] == "error"
    folder = media.folder(info["id"])
    import os

    os.utime(folder, (time.time() - media.LIFETIME - 10,) * 2)
    assert (
        client.post(
            f"/api/studio/converter/{info['id']}/convert", json={"format": "mp3"}
        ).status_code
        == 404
    )
    media.cleanup()
    assert not folder.exists()


@pytest.mark.asyncio
async def test_shared_runner_cancellation_kills_process(monkeypatch):
    started = asyncio.Event()
    stopped = asyncio.Event()

    class Process:
        returncode = None

        async def wait(self):
            await stopped.wait()

        def kill(self):
            self.returncode = -9
            stopped.set()

    async def create(*args, **kwargs):
        started.set()
        return Process()

    monkeypatch.setattr(media_ffmpeg.shutil, "which", lambda _: "/trusted/ffmpeg")
    monkeypatch.setattr(media_ffmpeg.asyncio, "create_subprocess_exec", create)
    job = asyncio.create_task(media_ffmpeg.run(["-version"]))
    await started.wait()
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert stopped.is_set()


def test_upload_body_limit_rejects_before_parsing(client):
    response = client.post(
        "/api/studio/converter/upload",
        content=b"small",
        headers={"content-length": str(media.MAX_UPLOAD + 1024**2 + 1)},
    )
    assert response.status_code == 413
    assert not media.root().exists()


def test_missing_runtime_does_not_offer_any_conversion_formats(client, monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)
    value = client.get("/api/studio/converter/config").json()
    assert not value["ready"]
    assert all(not item["available"] for item in value["formats"])


@real
@pytest.mark.asyncio
async def test_cancelled_conversion_cleans_output_and_keeps_source(client, monkeypatch):
    info = upload(client, wav())
    started = asyncio.Event()

    async def run(*args, **kwargs):
        (media.folder(info["id"]) / "output.tmp").write_bytes(b"partial")
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(media_ffmpeg, "run", run)
    task = asyncio.create_task(
        media.convert(info["id"], media.Options(format="mp3"), lambda percent: None)
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (media.folder(info["id"]) / "output.tmp").exists()
    assert (media.folder(info["id"]) / "source").read_bytes() == wav()
    assert info["id"] not in media._active


def test_webp_capability_uses_pillow_when_encoder_is_missing(client, monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: "/tools/" + name)
    monkeypatch.setattr(media_ffmpeg, "inventory", lambda: ({"png"}, {"image2"}))
    monkeypatch.setattr(media.features, "check", lambda feature: feature == "webp")
    assert next(row for row in media.config()["formats"] if row["id"] == "webp")["available"]
    monkeypatch.setattr(media.features, "check", lambda feature: False)
    assert not next(row for row in media.config()["formats"] if row["id"] == "webp")["available"]


@real
@pytest.mark.parametrize("quality", ["small", "balanced", "high"])
def test_pillow_webp_fallback_resizes_and_preserves_alpha(client, monkeypatch, quality):
    if not media.features.check("webp"):
        pytest.skip("Pillow WebP support unavailable")
    encoders, muxers = media_ffmpeg.inventory()
    monkeypatch.setattr(media_ffmpeg, "inventory", lambda: (encoders - {"libwebp"}, muxers))
    data = io.BytesIO()
    Image.new("RGBA", (800, 600), (200, 100, 50, 128)).save(data, "PNG")
    info = upload(client, data.getvalue())
    result, converted = convert(client, info, "webp", max_edge=640, quality=quality)
    assert result["filename"].endswith(".webp")
    with Image.open(io.BytesIO(converted)) as image:
        assert image.format == "WEBP"
        assert image.size == (640, 480)
        assert image.convert("RGBA").getpixel((100, 100))[3] == 128
    assert (media.folder(info["id"]) / "source").read_bytes() == data.getvalue()
    assert not (media.folder(info["id"]) / "webp-frame.png").exists()


@real
@pytest.mark.asyncio
async def test_cancelling_pillow_encoding_removes_intermediate_and_partial_output(
    client, monkeypatch
):
    if not media.features.check("webp"):
        pytest.skip("Pillow WebP support unavailable")
    encoders, muxers = media_ffmpeg.inventory()
    monkeypatch.setattr(media_ffmpeg, "inventory", lambda: (encoders - {"libwebp"}, muxers))
    info = upload(client, png())
    started = asyncio.Event()
    original = media_ffmpeg.run_process

    async def encode(executable, arguments, **kwargs):
        # FFmpeg extraction still runs through the real shared process helper.
        if arguments[0].endswith("webp_export_worker.py"):
            (media.folder(info["id"]) / "output.tmp").write_bytes(b"partial")
            started.set()
            await asyncio.Future()
        return await original(executable, arguments, **kwargs)

    monkeypatch.setattr(media_ffmpeg, "run_process", encode)
    task = asyncio.create_task(
        media.convert(info["id"], media.Options(format="webp"), lambda percent: None)
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    target = media.folder(info["id"])
    assert not (target / "webp-frame.png").exists()
    assert not (target / "output.tmp").exists()
    assert (target / "source").read_bytes() == png()
    assert info["id"] not in media._active


@real
@pytest.mark.parametrize("start,end,seconds", [(1, 2, 1), (1, 100, 2), (1, None, 2)])
def test_real_audio_trimming_uses_selected_times_and_clamps_file_end(client, start, end, seconds):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(24000)
        out.writeframes(b"\0\0" * 3 * 24000)
    info = upload(client, data.getvalue(), "long.wav")
    _, output = convert(client, info, "wav", trim_start=start, trim_end=end)
    with wave.open(io.BytesIO(output)) as result:
        assert result.getnframes() == seconds * 24000
    assert (media.folder(info["id"]) / "source").read_bytes() == data.getvalue()


@real
def test_trimmed_video_gif_and_still_frame_start_at_selected_time(client, tmp_path, monkeypatch):
    path = tmp_path / "colors.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=64x48:r=10:d=1",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x48:r=10:d=2",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    info = upload(client, path.read_bytes())
    _, video = convert(client, info, "mp4", trim_start=1.2, trim_end=2.2)
    inspection = asyncio.run(media.probe(media.folder(info["id"]) / "output"))
    assert abs(inspection["duration"] - 1) < 0.15
    for format in ("png", "gif", "webp"):
        if not next(row for row in media.config()["formats"] if row["id"] == format)["available"]:
            continue
        if format == "webp" and media.features.check("webp"):
            encoders, muxers = media_ffmpeg.inventory()
            monkeypatch.setattr(media_ffmpeg, "inventory", lambda: (encoders - {"libwebp"}, muxers))
        _, data = convert(client, info, format, trim_start=1.2, trim_end=2.2)
        with Image.open(io.BytesIO(data)) as image:
            red, _, blue = image.convert("RGB").getpixel((0, 0))
            assert blue > 180 and red < 60
            if format == "gif":
                assert image.n_frames > 1
                duration = 0
                for frame in range(image.n_frames):
                    image.seek(frame)
                    duration += image.info.get("duration", 0)
                assert abs(duration - 1000) < 150


def test_trim_schema_rejects_bad_order_nonfinite_and_injected_times(client):
    from pydantic import ValidationError

    for patch in (
        {"trim_start": -1},
        {"trim_start": float("inf")},
        {"trim_end": float("nan")},
        {"trim_start": 5, "trim_end": 5},
        {"trim_start": 1801},
        {"trim_start": "0;evil"},
    ):
        with pytest.raises(ValidationError):
            media.Options(format="mp4", **patch)


@real
def test_out_of_range_file_fails_individually_but_static_images_ignore_trim(client):
    audio = upload(client, wav())
    response = client.post(
        f"/api/studio/converter/{audio['id']}/convert",
        json={"format": "wav", "trim_start": 1, "trim_end": 2},
    )
    event = json.loads(response.text.splitlines()[-1])
    assert event["event"] == "error" and "trim" in event["message"].lower()
    assert audio["id"] not in media._active
    image = upload(client, png())
    _, data = convert(client, image, "png", trim_start=5, trim_end=10)
    with Image.open(io.BytesIO(data)) as result:
        assert result.size == (32, 24)


def photo():
    """A detailed picture, so its quality setting changes the file size a lot."""
    data = io.BytesIO()
    noise = Image.effect_noise((900, 700), 90).filter(ImageFilter.GaussianBlur(1))
    noise.convert("RGB").save(data, "PNG")
    return data.getvalue()


def moving_video(path, seconds=4):
    source = f"testsrc2=s=640x360:r=25:d={seconds}"
    tone = f"sine=frequency=440:duration={seconds}"
    command = [shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", source]
    command += ["-f", "lavfi", "-i", tone, "-c:v", "libx264", "-crf", "8", "-c:a", "aac"]
    subprocess.run([*command, "-shortest", str(path)], capture_output=True, check=True)
    return path.read_bytes()


@real
@pytest.mark.parametrize("format", ["jpeg", "webp"])
def test_image_target_size_keeps_the_best_quality_that_fits(client, format):
    if not next(row for row in media.config()["formats"] if row["id"] == format)["available"]:
        pytest.skip(f"{format} is unavailable")
    info = upload(client, photo())
    sizes = {}
    for target in (0.1, 0.2):
        result, data = convert(client, info, format, target_mb=target)
        assert len(data) == result["size"] <= target * 1024**2
        assert result["source_size"] == info["size"]
        with Image.open(io.BytesIO(data)) as image:
            assert image.size == (900, 700)
        sizes[target] = len(data)
    assert sizes[0.2] > sizes[0.1]


@real
def test_pillow_webp_fallback_respects_the_target_size(client, monkeypatch):
    if not media.features.check("webp"):
        pytest.skip("Pillow has no WebP support")
    encoders, muxers = media_ffmpeg.inventory()
    monkeypatch.setattr(media_ffmpeg, "inventory", lambda: (encoders - {"libwebp"}, muxers))
    info = upload(client, photo())
    _, data = convert(client, info, "webp", target_mb=0.15)
    assert 0 < len(data) <= 0.15 * 1024**2
    assert not (media.folder(info["id"]) / "webp-frame.png").exists()


@real
@pytest.mark.parametrize("format", ["mp4", "webm"])
def test_video_target_size_is_respected_and_keeps_audio(client, tmp_path, format):
    if not next(row for row in media.config()["formats"] if row["id"] == format)["available"]:
        pytest.skip(f"{format} is unavailable")
    info = upload(client, moving_video(tmp_path / "clip.mp4"))
    target = 0.25
    assert info["size"] > target * 1024**2
    _, data = convert(client, info, format, target_mb=target)
    assert target * 1024**2 * 0.4 < len(data) <= target * 1024**2
    output = asyncio.run(media.probe(media.folder(info["id"]) / "output"))
    assert output["audio"] and abs(output["duration"] - 4) < 0.3


@real
def test_impossible_target_size_is_explained_and_leaves_no_file(client, tmp_path):
    video = upload(client, moving_video(tmp_path / "clip.mp4", 10))
    noise = io.BytesIO()
    Image.effect_noise((900, 700), 90).convert("RGB").save(noise, "PNG")
    image = upload(client, noise.getvalue())
    for info, format in ((video, "mp4"), (image, "jpeg")):
        response = client.post(
            f"/api/studio/converter/{info['id']}/convert",
            json={"format": format, "target_mb": 0.05},
        )
        event = json.loads(response.text.splitlines()[-1])
        assert event["event"] == "error" and "target size" in event["message"], event
        assert not (media.folder(info["id"]) / "output.tmp").exists()
        assert info["id"] not in media._active


@pytest.mark.anyio
async def test_video_target_retries_with_a_lower_bitrate(tmp_path, monkeypatch):
    info = {"id": "x", "kind": "video", "duration": 10, "size": 50 * 1024**2, "audio": True}
    output = tmp_path / "output.tmp"
    rates = []
    monkeypatch.setattr(
        media, "arguments", lambda info, options, bitrates=None: rates.append(bitrates[0])
    )

    async def run(arguments, progress=None, timeout=300):
        output.write_bytes(b"0" * int((1.3 if len(rates) == 1 else 0.9) * 1024**2))

    monkeypatch.setattr(media_ffmpeg, "run", run)
    options = media.Options(format="mp4", target_mb=1)
    await media._encode_media(info, options, output, None)
    assert len(rates) == 2 and rates[1] < rates[0] / 1.3


def test_target_bitrates_never_exceed_the_source():
    info = {"kind": "video", "duration": 10, "size": 1024**2, "audio": False}
    video, audio = media.target_bitrates(info, media.Options(format="mp4", target_mb=100), 100e6)
    assert audio == 0 and video <= 1024**2 * 8 / 10


def test_target_size_is_only_accepted_where_it_works():
    from pydantic import ValidationError

    for format, target in (("png", 1), ("mp3", 1), ("gif", 1), ("mp4", 0), ("mp4", 500)):
        with pytest.raises(ValidationError):
            media.Options(format=format, target_mb=target)


def frames_of(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: Image.open(io.BytesIO(archive.read(name))) for name in archive.namelist()}


@real
@pytest.mark.parametrize("format", ["png", "jpeg", "webp"])
def test_video_frames_are_exported_at_the_chosen_interval(client, tmp_path, format):
    info = upload(client, moving_video(tmp_path / "clip.mp4", 7), "Holiday.mp4")
    result, data = convert(client, info, format, frame_every=2, max_edge=640)
    assert result["filename"] == "holiday.zip"
    frames = frames_of(data)
    extension = {"jpeg": "jpg"}.get(format, format)
    assert list(frames) == [
        f"{number + 1:03}-00m{number * 2:02}s.{extension}" for number in range(4)
    ]
    assert {image.size for image in frames.values()} == {(640, 360)}
    assert len({image.convert("RGB").tobytes() for image in frames.values()}) == 4
    assert [path.name for path in media.folder(info["id"]).iterdir() if path.is_dir()] == []


@real
def test_video_frames_show_the_named_moment_of_the_chosen_segment(client, tmp_path):
    source = tmp_path / "colors.mp4"
    colors = ["red", "lime", "blue", "white"]
    inputs = [
        part
        for color in colors
        for part in ("-f", "lavfi", "-i", f"color={color}:s=64x48:r=10:d=1")
    ]
    joined = "".join(f"[{index}:v]" for index in range(4)) + "concat=n=4:v=1:a=0"
    command = [shutil.which("ffmpeg"), "-v", "error", *inputs, "-filter_complex", joined]
    subprocess.run([*command, "-pix_fmt", "yuv420p", str(source)], check=True, capture_output=True)
    info = upload(client, source.read_bytes())
    _, data = convert(client, info, "png", frame_every=1, trim_start=1, trim_end=2.9)
    frames = frames_of(data)
    assert list(frames) == ["001-00m01s.png", "002-00m02s.png"]
    pixels = [image.convert("RGB").getpixel((9, 9)) for image in frames.values()]
    assert pixels[0][1] > 200 and pixels[0][2] < 60
    assert pixels[1][2] > 200 and pixels[1][1] < 60


@real
def test_too_many_frames_are_refused_and_images_ignore_the_interval(client, tmp_path, monkeypatch):
    info = upload(client, moving_video(tmp_path / "clip.mp4", 5))
    monkeypatch.setattr(media, "MAX_FRAMES", 3)
    response = client.post(
        f"/api/studio/converter/{info['id']}/convert", json={"format": "png", "frame_every": 1}
    )
    event = json.loads(response.text.splitlines()[-1])
    assert event["event"] == "error" and "too many images" in event["message"]
    result, _ = convert(client, upload(client, png()), "jpeg", frame_every=1)
    assert result["filename"].endswith(".jpg")


@real
def test_tracks_that_are_left_out_are_counted(client, tmp_path):
    (tmp_path / "a.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
    source = tmp_path / "film.mkv"
    command = [shutil.which("ffmpeg"), "-v", "error"]
    command += ["-f", "lavfi", "-i", "color=size=64x48:rate=8:duration=1"]
    command += ["-f", "lavfi", "-i", "sine=duration=1", "-i", str(tmp_path / "a.srt")]
    command += ["-map", "0", "-map", "1", "-map", "1", "-map", "2", "-c:v", "libx264"]
    subprocess.run([*command, "-c:a", "aac", "-c:s", "srt", str(source)], check=True)
    info = upload(client, source.read_bytes(), "film.mkv")
    assert (info["audio_tracks"], info["subtitle_tracks"]) == (2, 1)
    _, data = convert(client, info, "mp4")
    again = upload(client, data, "film.mp4")
    assert (again["audio_tracks"], again["subtitle_tracks"]) == (1, 0)


def test_the_docker_web_server_lets_every_studio_upload_through():
    """Uploads over 50 MB were refused, and those of one tool never arrived."""
    config = (Path(__file__).resolve().parents[2] / "nginx/nginx.conf").read_text()
    blocks = re.findall(r"location ~ (\S+) \{([^}]*client_max_body_size 101M;[^}]*)\}", config)
    assert blocks and all("proxy_pass http://backend_api;" in body for _, body in blocks)
    for tool in (audio_enhancement, api, transcription, video):
        router = tool.router
        path = f"/api{router.prefix}/upload"
        assert path.removeprefix("/api") in {route.path for route in router.routes}
        assert any(re.search(pattern, path) for pattern, _ in blocks), path

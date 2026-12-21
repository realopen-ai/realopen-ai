"""Media relocation preserves child-process WebP export and shared resources."""

from pathlib import Path
import subprocess
import sys

from PIL import Image, features
import pytest


def test_relocated_webp_worker_encodes_in_isolated_python(tmp_path):
    if not features.check("webp"):
        pytest.skip("Pillow WebP support unavailable")
    from app.services.media import converter

    source, output = tmp_path / "source.png", tmp_path / "output.tmp"
    Image.new("RGBA", (800, 600), (255, 0, 0, 128)).save(source)
    original = source.read_bytes()
    worker = Path(converter.__file__).with_name("webp_export_worker.py")
    subprocess.run(
        [sys.executable, "-I", str(worker), str(source), str(output), "80", "640"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    with Image.open(output) as image:
        assert image.format == "WEBP" and image.size == (640, 480)
        assert image.convert("RGBA").getpixel((100, 100))[3] == 128
    assert source.read_bytes() == original


def test_media_layout_keeps_storage_and_ffmpeg_shared(monkeypatch, tmp_path):
    from app.config import settings
    from app.services.media import (
        converter,
        ffmpeg,
        audio_exports,
        conversion_archive,
        studio_audio,
        studio_transcription,
    )
    from app.services.video import studio, continuation

    monkeypatch.setattr(type(settings), "get_data_dir", lambda self: tmp_path)
    assert converter.root() == tmp_path / "studio-conversions"
    assert studio_audio.root() == tmp_path / "studio-audio"
    assert studio_transcription.root() == tmp_path / "studio-transcripts"
    assert conversion_archive.media_converter is converter
    assert audio_exports.studio_audio is studio_audio
    for service in (converter, audio_exports, studio_transcription, studio, continuation):
        assert service.media_ffmpeg is ffmpeg
    assert audio_exports._slots is ffmpeg.slots
    assert studio_transcription.media_converter is converter
    assert studio.media_converter is converter and studio.studio_audio is studio_audio

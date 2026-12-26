"""Use the programs inside the installed app, run with the app's own Python.

env/bin/python3 inside.py RUNTIME_FOLDER
"""

import asyncio
import io
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "scripts"))

from native.config import Config  # noqa: E402


def check_files(cfg):
    fonts = cfg.env.get("FONTCONFIG_FILE")
    assert fonts and Path(fonts).is_file(), f"No font settings: {fonts}"
    # Compiled at build time: the installed app cannot do it later.
    for folder in (ROOT / "backend/app", ROOT / "env"):
        assert next(folder.rglob("__pycache__/*.pyc"), None), f"Nothing is compiled in {folder}"
    print("Files: fine")


def check_programs(cfg):
    path = cfg.env["PATH"]
    for name in ("ffmpeg", "ffprobe"):
        found = shutil.which(name, path=path)
        assert found and ROOT in Path(found).parents, f"{name} is not the app's own: {found}"
    clip = cfg.data / "clip.mp4"
    source = ["-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=10"]
    source += ["-f", "lavfi", "-i", "sine=duration=1"]
    for codecs, name in (
        (["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], clip),
        (["-c:v", "libvpx-vp9", "-c:a", "libopus"], clip.with_suffix(".webm")),
        (["-vn", "-c:a", "libmp3lame"], clip.with_suffix(".mp3")),
    ):
        command = ["ffmpeg", "-v", "error", "-y", *source, *codecs, str(name)]
        subprocess.run(command, env=cfg.env, check=True)
        assert name.stat().st_size > 1000
    print("Video and sound: fine")


def check_documents():
    import pymupdf
    from PIL import Image
    from weasyprint import HTML

    page = "<h1 style='font-size:60px'>Invoice 2041</h1><p style='font-size:40px'>مرحبا بالعالم</p>"
    pdf = HTML(string=page).write_pdf()
    document = pymupdf.open(stream=pdf)
    assert "Invoice 2041" in document[0].get_text()
    fonts = {font[3] for font in document[0].get_fonts()}
    assert len(fonts) > 1, f"No font for Arabic: {fonts}"
    picture = io.BytesIO()
    pixels = document[0].get_pixmap(dpi=150)
    Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples).save(picture, "PNG")

    from app.services.documents.ocr import recognize

    result = asyncio.run(recognize(picture.getvalue()))
    assert "2041" in result.text, result
    print("PDF export and text recognition: fine")


def check_internet():
    context = ssl.create_default_context()
    assert context.cert_store_stats()["x509_ca"] > 50, "No certificates: HTTPS would fail"
    print("Certificates: fine")


if __name__ == "__main__":
    if "INSIDE" not in os.environ:
        cfg = Config(ROOT)
        cfg.data.mkdir(parents=True, exist_ok=True)
        check_files(cfg)
        check_programs(cfg)
        env = {**cfg.env, "INSIDE": "1", "PYTHONPATH": str(ROOT / "backend")}
        sys.exit(subprocess.run([sys.executable, *sys.argv], env=env).returncode)
    check_documents()
    check_internet()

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
WINDOWS = os.name == "nt"
sys.path.insert(0, str(ROOT / "scripts"))

from native.config import Config, choose_ports  # noqa: E402
from native.processes import Processes  # noqa: E402
from native.services import Services  # noqa: E402


def check_files(cfg):
    fonts = cfg.env.get("FONTCONFIG_FILE")
    assert fonts and Path(fonts).is_file(), f"No font settings: {fonts}"
    # Compiled at build time: the installed app cannot do it later.
    for folder in (ROOT / "backend/app", ROOT / "env"):
        assert next(folder.rglob("__pycache__/*.pyc"), None), f"Nothing is compiled in {folder}"
    print("Files: fine")


def check_database(cfg):
    processes = Processes(cfg.data)
    services = Services(cfg, processes)
    try:
        services.database()
        zone = services.psql(
            "SELECT extract(hour FROM timestamptz '2026-07-01 12:00Z' AT TIME ZONE 'Asia/Tokyo')"
        )
        assert zone == "21", f"Time zones: {zone}"
        near = services.psql("SELECT '[1,2]'::vector <-> '[1,4]'")
        assert near == "2", f"Vectors: {near}"
    except BaseException:
        log = processes.logs / "postgres.log"
        print(log.read_text(errors="replace") if log.exists() else "No log")
        raise
    finally:
        processes.close()
    print("Database: fine")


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
        if WINDOWS and "libvpx-vp9" in codecs:
            continue  # not in its FFmpeg; the converter then does not offer WebM
        command = [shutil.which("ffmpeg", path=path), "-v", "error", "-y", *source, *codecs, str(name)]
        subprocess.run(command, env=cfg.env, check=True)
        assert name.stat().st_size > 1000
    print("Video and sound: fine")


def check_documents():
    import pikepdf
    import pypdfium2
    from weasyprint import HTML

    page = "<h1 style='font-size:60px'>Invoice 2041</h1><p style='font-size:40px'>مرحبا بالعالم</p>"
    pdf = HTML(string=page).write_pdf()
    page = pypdfium2.PdfDocument(pdf)[0]
    assert "Invoice 2041" in page.get_textpage().get_text_range()
    with pikepdf.open(io.BytesIO(pdf)) as document:
        fonts = {str(font.BaseFont) for font in document.pages[0].Resources.Font.values()}
    assert len(fonts) > 1, f"No font for Arabic: {fonts}"
    picture = io.BytesIO()
    page.render(scale=150 / 72).to_pil().save(picture, "PNG")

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
        choose_ports(cfg)
        cfg = Config(ROOT)
        check_files(cfg)
        check_database(cfg)
        check_programs(cfg)
        env = {**cfg.env, "INSIDE": "1", "PYTHONPATH": str(ROOT / "backend")}
        sys.exit(subprocess.run([sys.executable, *sys.argv], env=env).returncode)
    check_documents()
    check_internet()

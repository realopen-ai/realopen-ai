"""Contracts shared by document conversion and preview services."""

import asyncio
import io
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from PIL import Image

from app.services.documents import libreoffice, previews


@pytest.mark.asyncio
async def test_conversion_and_thumbnail_share_one_serialization_lock(tmp_path, monkeypatch):
    source = tmp_path / "deck.pptx"
    source.write_bytes(b"test presentation")
    lock = asyncio.Lock()
    monkeypatch.setattr(libreoffice, "_so_lock", lock)
    monkeypatch.setattr(libreoffice, "is_available", lambda: True)
    active = peak = 0
    output_directories = []

    async def convert(args):
        nonlocal active, peak
        assert lock.locked()
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.01)
            output = Path(args[args.index("--outdir") + 1])
            output_directories.append(output)
            format = args[args.index("--convert-to") + 1]
            target = output / f"{source.stem}.{format}"
            if format == "png":
                Image.new("RGB", (60, 40), "white").save(target)
            else:
                target.write_bytes(b"converted PDF")
            return 0, "", ""
        finally:
            active -= 1

    monkeypatch.setattr(libreoffice, "_run_soffice", convert)
    pdf, thumbnail = await asyncio.gather(
        libreoffice.convert_pptx_to_pdf(source),
        previews.render_pptx_thumbnail(source),
    )
    assert pdf == source.with_suffix(".pdf")
    assert pdf.read_bytes() == b"converted PDF"
    assert thumbnail
    with Image.open(io.BytesIO(thumbnail)) as image:
        assert image.format == "JPEG"
        assert image.size == (60, 40)
    assert peak == 1
    assert len(output_directories) == 2
    assert not lock.locked()
    assert not next(path for path in output_directories if path != tmp_path).exists()


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
async def test_libreoffice_starts_with_macros_switched_off(tmp_path, monkeypatch):
    fake = tmp_path / "soffice"
    fake.write_text('#!/bin/sh\ncat "$HOME/user/registrymodifications.xcu"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(libreoffice, "_find_soffice", lambda: str(fake))
    code, profile, _ = await libreoffice._run_soffice(["--convert-to", "pdf"])
    values = {
        prop.get("{http://openoffice.org/2001/registry}name"): prop.findtext("value")
        for prop in ElementTree.fromstring(profile.encode()).iter("prop")
    }
    assert code == 0
    assert values == {"DisableMacrosExecution": "true", "MacroSecurityLevel": "3"}


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
@pytest.mark.asyncio
@pytest.mark.parametrize("stopped", [True, False])
async def test_a_stopped_or_late_conversion_ends_with_its_helpers(tmp_path, monkeypatch, stopped):
    """LibreOffice went on after the request was stopped."""
    pids = tmp_path / "pids"
    launcher = tmp_path / "soffice"
    launcher.write_text(
        f'#!/bin/sh\nsleep 60 &\necho $$ $! > "{pids}.new"\nmv "{pids}.new" "{pids}"\nwait\n'
    )
    launcher.chmod(0o700)
    monkeypatch.setattr(libreoffice, "_find_soffice", lambda: str(launcher))

    def alive(pid):
        state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True)
        return state.stdout.strip()[:1] not in ("", "Z")

    task = asyncio.create_task(libreoffice._run_soffice([], timeout=60 if stopped else 2))
    async with asyncio.timeout(20):
        while not pids.exists():
            await asyncio.sleep(0.02)
        started = pids.read_text().split()
        assert len(started) == 2 and all(map(alive, started))
        if stopped:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert (await task)[0] == -1
        while any(map(alive, started)):
            await asyncio.sleep(0.02)

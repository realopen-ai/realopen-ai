"""Contracts shared by document conversion and preview services."""

import asyncio
import io
from pathlib import Path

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

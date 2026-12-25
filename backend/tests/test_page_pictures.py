"""Drawings and photos are found inside a scanned page, and nothing else is."""

import io

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw

from app.services.documents import extraction, ocr
from app.services.documents.page_pictures import cut_pictures, find_pictures

LINE = (100, 900, 700, 40)


def scan(*, photo=None, drawing=None, box=None):
    """A page photographed in uneven light, with a line of text."""
    y, x = np.mgrid[0:1400, 0:1000]
    light = 235 - 60 * (x / 1000) ** 2 - 30 * (y / 1400)
    page = Image.fromarray(np.repeat(light[..., None], 3, 2).astype("uint8"))
    pen = ImageDraw.Draw(page)
    pen.rectangle((LINE[0], LINE[1], LINE[0] + LINE[2], LINE[1] + LINE[3]), fill="black")
    if photo:
        left, top, right, bottom = photo
        noise = np.random.default_rng(1).integers(
            0, 200, ((bottom - top) // 8, (right - left) // 8, 3)
        )
        spots = Image.fromarray(noise.astype("uint8")).resize((right - left, bottom - top), 0)
        page.paste(spots, (left, top))
    if drawing:
        left, top, right, bottom = drawing
        for step in range(0, right - left, 40):
            pen.line((left + step, top, right - step, bottom), fill="black", width=5)
        pen.ellipse(drawing, outline="black", width=6)
    if box:
        pen.rectangle(box, fill="purple")
    return page


WORDS = [{"text": "Rent", "confidence": 95.0, "box": list(LINE)}]


def near(area, box):
    found = (area.left * 1000, area.top * 1400, area.right * 1000, area.bottom * 1400)
    return all(abs(a - b) <= 24 for a, b in zip(found, box))


@pytest.mark.parametrize("kind", ["photo", "drawing"])
def test_a_picture_is_found_where_it_is(kind):
    box = (300, 200, 700, 600)
    (area,) = find_pictures(scan(**{kind: box}), WORDS)
    assert near(area, box)


def test_text_shadows_and_colored_boxes_are_no_pictures():
    assert find_pictures(scan(), WORDS) == []
    assert find_pictures(scan(box=(300, 200, 700, 400)), WORDS) == []


def test_a_strip_is_not_searched():
    assert find_pictures(Image.new("RGB", (100, 2000), "white"), []) == []
    assert find_pictures(Image.new("RGB", (2000, 100), "white"), []) == []


def test_the_pictures_are_cut_out():
    out = io.BytesIO()
    scan(photo=(300, 200, 700, 600)).save(out, "PNG")
    (data,) = cut_pictures(out.getvalue(), WORDS)
    with Image.open(io.BytesIO(data)) as picture:
        assert picture.format == "JPEG"
        assert 400 <= picture.width <= 480 and 400 <= picture.height <= 480


@pytest.mark.asyncio
@pytest.mark.parametrize(("text", "sizes"), [("The rent is due. " * 40, 1), ("Rent", 1)])
async def test_a_read_page_gives_its_pictures_instead_of_itself(monkeypatch, text, sizes):
    out = io.BytesIO()
    scan(photo=(300, 200, 700, 600)).save(out, "JPEG")
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=500, height=700)
        page.insert_image(page.rect, stream=out.getvalue())
        data = pdf.tobytes()

    async def recognize(image, language, *, engine=None):
        return ocr.OCRResult(text, "test", language, WORDS)

    monkeypatch.setattr(extraction.ocr, "recognize", recognize)
    result, snapshot = await extraction.extract(data, "scan.pdf", "eng")
    assert len(result.images) == len(snapshot["images"]) == sizes
    # Without enough text, the whole page is described as before.
    assert result.images[0].fills_page is (text == "Rent")


@pytest.mark.asyncio
async def test_only_the_largest_pictures_are_kept_and_scans_do_not_count(monkeypatch):
    with pymupdf.open() as pdf:
        for number in range(3):
            out = io.BytesIO()
            scan(photo=(300, 200, 700, 600 + 40 * number)).save(out, "JPEG")
            page = pdf.new_page(width=500, height=700)
            page.insert_image(page.rect, stream=out.getvalue())
        data = pdf.tobytes()

    async def recognize(image, language, *, engine=None):
        return ocr.OCRResult("The rent is due. " * 40, "test", language, WORDS)

    monkeypatch.setattr(extraction.ocr, "recognize", recognize)
    monkeypatch.setattr(extraction, "MAX_PICTURES", 2)
    result, _ = await extraction.extract(data, "scan.pdf", "eng")
    assert [image.page_number for image in result.images] == [2, 3]  # the largest

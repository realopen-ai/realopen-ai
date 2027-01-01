"""Pictures of a PDF are read in any color format, once, and only when useful."""

import io

import fitz
from PIL import Image, ImageCms, ImageDraw
from pptx import Presentation
import pytest

from app.services.documents import extraction, ocr, pdf_images
from app.services.documents.pdf_images import pdf_pictures
from app.services.documents.formats import extract_content


def picture(mode="RGB", kind="PNG", size=(200, 120), **options):
    """Red on the left, white on the right (dark and light in gray)."""
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).rectangle((0, 0, size[0] // 2, size[1]), fill="red")
    if mode == "RGBA":
        image = image.convert("RGBA")
        image.paste((0, 0, 0, 0), (size[0] // 2, 0, *size))
    else:
        image = image.convert(mode)
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def pdf(*pages, text=""):
    """Each page is a list of (picture, box)."""
    with fitz.open() as document:
        for items in pages:
            page = document.new_page(width=600, height=800)
            for data, box in items:
                page.insert_image(fitz.Rect(box), stream=data)
            if text:
                page.insert_textbox(fitz.Rect(20, 20, 580, 780), text)
        return document.tobytes()


BOX = (100, 100, 300, 220)
PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


@pytest.mark.parametrize(
    "data",
    [
        picture(),
        picture(icc_profile=PROFILE),
        picture("P"),
        picture("RGBA"),
        picture(kind="JPEG"),
        picture("CMYK", "JPEG"),
        picture("CMYK", "TIFF"),
    ],
    ids=["rgb", "icc", "palette", "transparent", "jpeg", "cmyk-jpeg", "cmyk"],
)
def test_every_color_format_is_read_with_its_colors(data):
    (found,) = pdf_pictures(pdf([(data, BOX)]))
    with Image.open(io.BytesIO(found.data)) as image:
        left, right = (image.convert("RGB").getpixel((x, 60)) for x in (30, 170))
    assert left[0] > 180 and left[1] < 90 and left[2] < 90
    assert min(right) > 240
    assert (found.page_number, found.fills_page) == (1, False)


@pytest.mark.parametrize("mode", ["L", "1"])
def test_gray_and_black_and_white(mode):
    (found,) = pdf_pictures(pdf([(picture(mode), BOX)]))
    with Image.open(io.BytesIO(found.data)) as image:
        assert min(image.convert("RGB").getpixel((170, 60))) > 240


def test_a_logo_is_read_once_and_icons_are_left_out():
    logo, icon = picture(), picture("L", size=(64, 64))
    pages = [[(logo, BOX), (icon, (10, 10, 30, 30))] for _ in range(5)]
    assert [found.page_number for found in pdf_pictures(pdf(*pages))] == [1]


def test_the_same_logo_on_every_slide_is_kept_once():
    deck = Presentation()
    for _ in range(3):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_picture(io.BytesIO(picture()), 0, 0)
    out = io.BytesIO()
    deck.save(out)
    assert len(extract_content(out.getvalue(), "deck.pptx").images) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("text,kept", [("", 1), ("A page with its own words. " * 20, 0)])
async def test_a_scan_is_kept_only_when_its_page_has_no_text(monkeypatch, text, kept):
    async def nothing(*args):
        return ocr.OCRResult("", "test", "eng")

    monkeypatch.setattr(extraction.ocr, "recognize", nothing)
    file = pdf([(picture(size=(600, 800)), (0, 0, 600, 800))], text=text)
    result, snapshot = await extraction.extract(file, "scan.pdf", "eng")
    assert len(result.images) == len(snapshot["images"]) == kept


def test_pictures_of_a_long_pdf_are_read():
    import pymupdf

    with pymupdf.open() as document:
        for _ in range(230):
            document.new_page().insert_text((50, 50), "Enough words on this page to skip OCR.")
        document[220].insert_image(pymupdf.Rect(50, 100, 130, 180), stream=picture())
        result = extract_content(document.tobytes(), "a.pdf")
    assert [image.page_number for image in result.images] == [221]


def test_scans_do_not_take_the_place_of_pictures(monkeypatch):
    import pymupdf

    monkeypatch.setattr(pdf_images, "MAX_PICTURES", 2)
    monkeypatch.setattr(pdf_images, "MAX_FULL_PAGES", 1)
    with pymupdf.open() as document:
        for number in range(4):
            page = document.new_page(width=600, height=800)
            page.insert_image(page.rect, stream=picture(size=(300, 400 + number)))
        for number in range(3):
            page = document.new_page(width=600, height=800)
            box = pymupdf.Rect(50, 100, 130, 180)
            page.insert_image(box, stream=picture(size=(100, 100 + number)))
        found = list(pdf_images.pdf_pictures(document.tobytes()))
    assert [(item.page_number, item.fills_page) for item in found] == [
        (1, True),
        (5, False),
        (6, False),
    ]


def test_a_photo_is_taken_from_the_file_as_it_is():
    photo = picture(kind="JPEG")
    (found,) = pdf_pictures(pdf([(photo, BOX)]))
    assert (found.data, found.format) == (photo, "JPEG")


def test_a_see_through_photo_is_shown_on_white():
    photo = Image.open(io.BytesIO(picture(size=(200, 120)))).convert("RGB")
    jpeg, mask = io.BytesIO(), io.BytesIO()
    photo.save(jpeg, "JPEG")
    Image.linear_gradient("L").resize((200, 120)).save(mask, "PNG")
    with fitz.open() as document:
        page = document.new_page(width=600, height=800)
        page.insert_image(fitz.Rect(BOX), stream=jpeg.getvalue(), mask=mask.getvalue())
        (found,) = pdf_pictures(document.tobytes())
    with Image.open(io.BytesIO(found.data)) as image:
        above, below = (image.convert("RGB").getpixel((30, y)) for y in (5, 114))
    assert min(above) > 220 and below[0] > 220 and below[1] < 40


def test_pictures_inside_a_group_are_found():
    with fitz.open() as document, fitz.open(stream=pdf([(picture(), BOX)])) as other:
        page = document.new_page(width=600, height=800)
        page.show_pdf_page(fitz.Rect(0, 0, 300, 400), other, 0)
        found = list(pdf_pictures(document.tobytes()))
    assert [(item.page_number, item.fills_page) for item in found] == [(1, False)]


def drawn(draw=lambda pen: None, background="white", size=(400, 300)):
    image = Image.new("RGB", size, background)
    draw(ImageDraw.Draw(image))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize(
    ("data", "empty"),
    [
        (drawn(background="black"), True),
        (drawn(lambda pen: pen.rectangle((2, 2, 397, 297), outline="black", width=8)), True),
        (drawn(lambda pen: pen.line((60, 60, 340, 240), fill="black")), False),
        (drawn(lambda pen: pen.ellipse((150, 100, 250, 200), outline="gray")), False),
        (drawn(lambda pen: pen.text((180, 140), "Aorta", fill="black")), False),
        (b"not a picture", False),
    ],
)
def test_an_empty_picture_is_recognized(data, empty):
    assert pdf_images.is_empty(data) is empty


@pytest.mark.asyncio
async def test_empty_pictures_are_not_kept():
    file = pdf([(drawn(), BOX), (picture(), (100, 400, 300, 520))], text="Some words. " * 20)
    result, snapshot = await extraction.extract(file, "a.pdf", "eng")
    assert len(result.images) == len(snapshot["images"]) == 1

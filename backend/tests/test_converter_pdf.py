"""PDF pages become images, and images become PDFs, in a separate process."""

import io
import json
import zipfile

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api import converter as api
from app.services.media import converter as media
from tests.test_media_converter import convert, photo, png, real, upload, wav


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "root", lambda: tmp_path / "conversions")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    return TestClient(app)


def pdf(pages=1, size=(300, 200), **options):
    with pymupdf.open() as document:
        for number in range(pages):
            page = document.new_page(width=size[0], height=size[1])
            page.insert_text((30, 60), f"Page {number + 1}")
        return document.tobytes(**options)


def picture(color, size=(300, 150), format="PNG", **options):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, format, **options)
    return data.getvalue()


def post_combine(client, *infos):
    return client.post(
        "/api/studio/converter/combine", json={"ids": [info["id"] for info in infos]}
    )


@real
@pytest.mark.parametrize("format", ["png", "jpeg", "webp", "tiff"])
def test_single_page_becomes_one_image_at_the_chosen_resolution(client, format):
    info = upload(client, pdf(), "Invoice.pdf")
    assert (info["kind"], info["pages"], info["audio"]) == ("document", 1, False)
    for dpi in (72, 150):
        result, data = convert(client, info, format, dpi=dpi)
        assert result["filename"].startswith("invoice.")
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == format.upper()
            assert abs(image.width - 300 * dpi / 72) <= 1


@real
def test_pages_are_zipped_in_order(client):
    info = upload(client, pdf(11), "Report.pdf")
    result, data = convert(client, info, "png", dpi=72)
    assert result["filename"] == "report.zip"
    response = client.get(result["download_url"])
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        assert names == [f"page-{number:02}.png" for number in range(1, 12)]
        for name in names:
            with Image.open(io.BytesIO(archive.read(name))) as image:
                assert image.size == (300, 200)


@real
def test_huge_pages_are_rendered_within_the_pixel_limit(client):
    info = upload(client, pdf(size=(5000, 4000)))
    _, data = convert(client, info, "jpeg", dpi=300)
    with Image.open(io.BytesIO(data)) as image:
        assert 24_000_000 < image.width * image.height < 25_100_000


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.7\nnot really",
        pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner"),
        pdf(201),
    ],
    ids=["damaged", "protected", "too many pages"],
)
def test_unreadable_pdfs_are_refused_without_leaving_files(client, data):
    response = client.post(
        "/api/studio/converter/upload", files={"file": ("a.pdf", data, "application/pdf")}
    )
    assert response.status_code == 422 and "PDF" in response.json()["detail"]
    assert not any(media.root().iterdir())


@real
def test_documents_refuse_media_formats_and_target_sizes(client):
    info = upload(client, pdf())
    for options in (
        {"format": "mp4"},
        {"format": "mp3"},
        {"format": "jpeg", "target_mb": 1},
    ):
        response = client.post(f"/api/studio/converter/{info['id']}/convert", json=options)
        assert json.loads(response.text.splitlines()[-1])["event"] == "error"


@real
def test_images_are_combined_in_order_with_orientation_and_without_metadata(client):
    exif = Image.Exif()
    exif[0x0112] = 6  # The camera was turned: shown as 150 x 300.
    exif[0x010F] = "SecretCamera"
    infos = [
        upload(client, picture("red")),
        upload(client, picture("blue", format="JPEG", exif=exif)),
        upload(client, png()),
    ]
    response = post_combine(client, *infos)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert b"SecretCamera" not in response.content
    with pymupdf.open(stream=response.content, filetype="pdf") as document:
        shapes = [page.rect.width / page.rect.height for page in document]
        assert [round(shape, 2) for shape in shapes] == [2, 0.5, 1.33]
        colors = [page.get_pixmap().pixel(5, 5) for page in document]
    assert colors[0] == (255, 0, 0)
    assert colors[1][2] > 240 and colors[1][0] < 15
    assert colors[2][0] == 255 and 120 < colors[2][1] < 135  # Half-transparent red on white.
    assert not media._active


@real
def test_single_image_converts_to_a_pdf(client):
    result, data = convert(client, upload(client, png(), "Scan.png"), "pdf")
    assert result["filename"] == "scan.pdf" and data.startswith(b"%PDF-")


@real
def test_combining_refuses_other_files_duplicates_busy_and_missing_uploads(client):
    image, audio = upload(client, png()), upload(client, wav())
    assert post_combine(client, image, audio).status_code == 422
    assert post_combine(client, image, image).status_code == 422
    media._active.add(image["id"])
    try:
        assert post_combine(client, image).status_code == 409
    finally:
        media._active.discard(image["id"])
    media.delete(image["id"])
    assert post_combine(client, image).status_code == 404


def scanned_pdf(pages=2):
    """Photographs with a line of real text, like a scanned report."""
    with pymupdf.open() as document:
        for number in range(pages):
            page = document.new_page(width=595, height=842)
            page.insert_image(pymupdf.Rect(40, 80, 555, 480), stream=photo())
            page.insert_text((40, 60), f"Searchable title {number + 1}")
        document.set_metadata({"author": "SecretAuthor"})
        return document.tobytes()


@real
def test_compressing_a_pdf_shrinks_pictures_and_keeps_text_and_pages(client):
    info = upload(client, scanned_pdf(), "Scan.pdf")
    sizes = []
    for quality in ("high", "balanced", "small"):
        result, data = convert(client, info, "pdf", quality=quality)
        assert result["filename"] == "scan.pdf" and result["source_size"] == info["size"]
        assert b"SecretAuthor" not in data
        with pymupdf.open(stream=data, filetype="pdf") as document:
            assert document.metadata["author"] == ""
            assert [page.get_text().strip() for page in document] == [
                "Searchable title 1",
                "Searchable title 2",
            ]
            assert all(page.get_images() for page in document)
        sizes.append(len(data))
    assert info["size"] > sizes[0] > sizes[1] > sizes[2]


@real
def test_compressing_a_pdf_to_a_target_size(client):
    info = upload(client, scanned_pdf())
    _, small = convert(client, info, "pdf", quality="small")
    target = len(small) * 1.05 / 1024**2
    _, data = convert(client, info, "pdf", target_mb=target)
    assert len(data) <= target * 1024**2


@real
def test_an_unreachable_pdf_size_is_explained(client):
    info = upload(client, scanned_pdf())
    response = client.post(
        f"/api/studio/converter/{info['id']}/convert", json={"format": "pdf", "target_mb": 0.05}
    )
    event = json.loads(response.text.splitlines()[-1])
    assert event["event"] == "error" and "that small" in event["message"]


def looks(data):
    """The colors of each page, at a few places."""
    with pymupdf.open(stream=data, filetype="pdf") as document:
        pages = [page.get_pixmap() for page in document]
        return [[page.pixel(x, 60) for x in (20, 60, 100, 140, 180)] for page in pages]


@real
def test_compressing_a_pdf_keeps_masks_and_the_colors_of_print(client):
    noise = Image.effect_noise((1200, 720), 40).convert("RGB")
    left = Image.new("RGB", (600, 720), (200, 60, 30))
    noise.paste(Image.blend(noise.crop((0, 0, 600, 720)), left, 0.9), (0, 0))

    def stored(kind, mode="RGB", **options):
        data = io.BytesIO()
        noise.convert(mode).save(data, kind, **options)
        return data.getvalue()

    fading = io.BytesIO()
    Image.linear_gradient("L").rotate(90).resize((1200, 720)).save(fading, "PNG")
    with pymupdf.open() as document:
        for data, mask in (
            (stored("PNG"), None),
            (stored("PNG"), fading.getvalue()),
            (stored("JPEG", "CMYK"), None),
            (stored("TIFF", "CMYK"), None),
            (stored("PNG", "L"), None),
        ):
            page = document.new_page(width=200, height=120)
            page.insert_image(page.rect, stream=data, mask=mask)
        original = document.tobytes()
    _, small = convert(client, upload(client, original, "a.pdf"), "pdf", quality="balanced")
    assert len(small) < len(original) / 4
    with pymupdf.open(stream=small, filetype="pdf") as document:
        for page in document:
            [picture] = page.get_images()
            assert (picture[2], picture[8]) == (417, "DCTDecode")
    for before, after in zip(looks(original), looks(small)):
        for one, other in zip(before, after):
            assert max(abs(a - b) for a, b in zip(one, other)) < 45


@real
def test_a_logo_stored_on_each_page_is_kept_once(client):
    logo = photo()
    with pymupdf.open() as document:
        for _ in range(4):
            with pymupdf.open() as one:
                page = one.new_page()
                page.insert_image(pymupdf.Rect(40, 40, 140, 140), stream=logo)
                document.insert_pdf(one)
        original = document.tobytes()
    _, small = convert(client, upload(client, original, "a.pdf"), "pdf", quality="high")
    with pymupdf.open(stream=small, filetype="pdf") as document:
        assert len({page.get_images()[0][0] for page in document}) == 1


@real
def test_already_compact_pictures_are_left_alone(client):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_image(page.rect, stream=picture("navy", (8, 8), "JPEG", quality=5))
        info = upload(client, document.tobytes(garbage=4, deflate=True, use_objstms=1))
    _, data = convert(client, info, "pdf", quality="high")
    assert len(data) <= info["size"] * 1.1


@real
def test_target_sizes_for_pdf_apply_only_to_pdf_sources(client):
    info = upload(client, png())
    response = client.post(
        f"/api/studio/converter/{info['id']}/convert", json={"format": "pdf", "target_mb": 1}
    )
    assert json.loads(response.text.splitlines()[-1])["event"] == "error"

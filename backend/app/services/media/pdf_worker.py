"""Read, render and build PDF files in a cancellable child process.

Usage: pdf_worker.py info SOURCE OUTPUT
       pdf_worker.py render SOURCE OUTPUT FORMAT QUALITY DPI MAX_BYTES
       pdf_worker.py build OUTPUT IMAGE...
       pdf_worker.py compress SOURCE OUTPUT LEVEL [MAX_BYTES]
"""

import io
import json
import os
import sys
import zipfile

import pymupdf
from PIL import Image, ImageOps

MAX_PAGES = 200
MAX_PIXELS = 25_000_000
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP", "TIFF", "BMP", "GIF")
# Images carry no reliable print size, so pages use a common screen-document density.
PAGE_DPI = 150
# (resolution, JPEG quality) of the pictures in a compressed PDF, best first.
COMPRESSION = {"high": (200, 85), "balanced": (150, 70), "small": (100, 50), "minimum": (72, 30)}


def open_pdf(source):
    document = pymupdf.open(source, filetype="pdf")
    if document.needs_pass:
        raise ValueError("Password-protected PDF")
    if not 1 <= document.page_count <= MAX_PAGES:
        raise ValueError("Unsupported page count")
    return document


def info(source, output):
    with open_pdf(source) as document:
        page = document[0].rect
        value = {
            "pages": document.page_count,
            "width": round(page.width),
            "height": round(page.height),
            "metadata": document.metadata or {},
        }
    with open(output, "w") as file:
        json.dump(value, file)


def render_page(page, format, quality, dpi):
    zoom = dpi / 72
    pixels = page.rect.width * page.rect.height * zoom * zoom
    if pixels > MAX_PIXELS:
        zoom *= (MAX_PIXELS / pixels) ** 0.5
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    data = io.BytesIO()
    options = {"dpi": (round(zoom * 72),) * 2}
    if format in ("jpeg", "webp"):
        options["quality"] = quality
    image.save(data, format.upper(), **options)
    return data.getvalue()


def render(source, output, format, quality, dpi, limit):
    """Write the only page as an image, or every page into a ZIP."""
    extension = {"jpeg": "jpg"}.get(format, format)
    with open_pdf(source) as document:
        count = document.page_count
        if count == 1:
            with open(output, "wb") as file:
                file.write(render_page(document[0], format, quality, dpi))
            return
        total = 0
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
            for number, page in enumerate(document, 1):
                data = render_page(page, format, quality, dpi)
                total += len(data)
                if total > limit:
                    raise ValueError("The rendered pages are too large")
                archive.writestr(f"page-{number:0{len(str(count))}}.{extension}", data)
                # The shared process runner reads progress in FFmpeg's format.
                print(f"out_time_us={number * 1_000_000}", flush=True)


def page_image(path):
    """Re-encode an image, which also drops its metadata."""
    with Image.open(path, formats=IMAGE_FORMATS) as image:
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise ValueError("Image is too large")
        photo = image.format in ("JPEG", "WEBP")
        image = ImageOps.exif_transpose(image).convert("RGBA")
    page = Image.new("RGB", image.size, "white")
    page.paste(image, mask=image.getchannel("A"))
    data = io.BytesIO()
    if photo:
        page.save(data, "JPEG", quality=92)
    else:
        page.save(data, "PNG")
    return page.size, data.getvalue()


def build(output, sources):
    with pymupdf.open() as document:
        for path in sources:
            (width, height), data = page_image(path)
            scale = 72 / PAGE_DPI
            page = document.new_page(width=width * scale, height=height * scale)
            page.insert_image(page.rect, stream=data)
        document.set_metadata({})
        document.save(output, garbage=3, deflate=True)


def compress(source, output, level, limit=None):
    """Shrink pictures; text and drawings stay sharp. A limit tries every level in turn.

    The caller checks the final size: the smallest attempt can still exceed the limit.
    """

    def save(pictures=None):
        with open_pdf(source) as document:
            if pictures:
                dpi, quality = pictures
                document.rewrite_images(dpi_threshold=dpi + 1, dpi_target=dpi, quality=quality)
            document.set_metadata({})
            document.del_xml_metadata()
            document.save(output, garbage=4, deflate=True, use_objstms=1)
        return os.path.getsize(output)

    for name in COMPRESSION if limit else (level,):
        size = save(COMPRESSION[name])
        if limit and size <= limit:
            return
    if size >= os.path.getsize(source):
        save()  # The pictures were already compact: leave them as they are.


if __name__ == "__main__":
    command, *values = sys.argv[1:]
    if command == "info":
        info(*values)
    elif command == "render":
        source, output, format, quality, dpi, limit = values
        render(source, output, format, int(quality), int(dpi), int(limit))
    elif command == "build":
        build(values[0], values[1:])
    elif command == "compress":
        source, output, level, *limit = values
        compress(source, output, level, *map(int, limit))
    else:
        raise SystemExit("Unknown command")

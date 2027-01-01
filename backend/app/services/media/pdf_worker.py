"""Read, render and build PDF files in a cancellable child process.

Usage: pdf_worker.py info SOURCE OUTPUT
       pdf_worker.py render SOURCE OUTPUT FORMAT QUALITY DPI MAX_BYTES
       pdf_worker.py build OUTPUT IMAGE...
       pdf_worker.py compress SOURCE OUTPUT LEVEL [MAX_BYTES]
"""

import hashlib
import io
import json
import os
import struct
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream
from PIL import Image, ImageChops, ImageOps

# This program starts alone, without the folder of the app.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.services.documents.pdfium import draw, shown_pictures  # noqa: E402
from app.services.documents.pdfium import open_pdf as open_any_pdf  # noqa: E402

MAX_PAGES = 200
MAX_PIXELS = 25_000_000
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP", "TIFF", "BMP", "GIF")
# Images carry no reliable print size, so pages use a common screen-document density.
PAGE_DPI = 150
# (resolution, JPEG quality) of the pictures in a compressed PDF, best first.
COMPRESSION = {"high": (200, 85), "balanced": (150, 70), "small": (100, 50), "minimum": (72, 30)}


@contextmanager
def open_pdf(source):
    with open_any_pdf(Path(source), forms=True) as document:
        if not 1 <= len(document) <= MAX_PAGES:
            raise ValueError("Unsupported page count")
        yield document


def info(source, output):
    with open_pdf(source) as document:
        width, height = document[0].get_size()
        found = document.get_metadata_dict()
        names = {name[0].lower() + name[1:]: value for name, value in found.items()}
        value = {
            "pages": len(document),
            "width": round(width),
            "height": round(height),
            "metadata": names,
        }
    with open(output, "w") as file:
        json.dump(value, file)


def render_page(page, format, quality, dpi):
    zoom = dpi / 72
    pixels = page.get_width() * page.get_height() * zoom * zoom
    if pixels > MAX_PIXELS:
        zoom *= (MAX_PIXELS / pixels) ** 0.5
    image = draw(page, zoom)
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
        count = len(document)
        if count == 1:
            with open(output, "wb") as file:
                file.write(render_page(document[0], format, quality, dpi))
            return
        total = 0
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
            for number, page in enumerate(document, 1):
                data = render_page(page, format, quality, dpi)
                page.close()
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


def embedded(document, data):
    """A JPEG or PNG from page_image as a picture of the PDF, without coding it again."""
    with Image.open(io.BytesIO(data)) as image:
        picture = {
            "Type": Name.XObject,
            "Subtype": Name.Image,
            "Width": image.width,
            "Height": image.height,
            "ColorSpace": Name.DeviceRGB,
            "BitsPerComponent": 8,
        }
        if image.format == "JPEG":
            return Stream(document, data, Filter=Name.DCTDecode, **picture)
    # The lines of a PNG are packed the same way in a PDF.
    lines, at = [], 8
    while at < len(data):
        (size,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            lines.append(data[at + 8 : at + 8 + size])
        at += 12 + size
    rows = Dictionary(Predictor=15, Colors=3, Columns=picture["Width"])
    return Stream(document, b"".join(lines), Filter=Name.FlateDecode, DecodeParms=rows, **picture)


def save_small(document, output):
    document.save(
        output,
        object_stream_mode=pikepdf.ObjectStreamMode.generate,
        compress_streams=True,
        recompress_flate=True,
    )


def build(output, sources):
    with pikepdf.new() as document:
        for path in sources:
            size, data = page_image(path)
            width, height = (side * 72 / PAGE_DPI for side in size)
            page = Dictionary(
                Type=Name.Page,
                MediaBox=[0, 0, width, height],
                Resources=Dictionary(XObject=Dictionary(Picture=embedded(document, data))),
                Contents=Stream(document, f"{width} 0 0 {height} 0 0 cm /Picture Do".encode()),
            )
            document.pages.append(pikepdf.Page(document.make_indirect(page)))
        save_small(document, output)


def digest(data):
    return hashlib.sha256(data).digest()


def resolutions(source):
    """The lowest resolution at which each picture is shown."""
    found = {}
    with open_pdf(source) as document:
        for page in document:
            for shown in shown_pictures(page):
                key = digest(shown.image.get_data())
                found[key] = min(shown.dots_per_inch, found.get(key, float("inf")))
            page.close()
    return found


def shrink(picture, resolution, dpi, quality):
    """Store a picture with fewer pixels, as JPEG, when that makes it smaller."""
    stored = picture.read_raw_bytes()
    indexed = isinstance(space := picture.get("/ColorSpace"), Array) and space[0] == Name.Indexed
    if isinstance(picture.get("/Mask"), Array) or (indexed and "/Decode" in picture):
        return  # its exact numbers have a meaning that a JPEG does not keep
    try:
        # The numbers as they are stored: the PDF still says what they mean.
        image = pikepdf.PdfImage(picture).as_pil_image(apply_decode_array=False, apply_mask=False)
    except Exception:
        return  # a rare format stays as it is
    if image.mode == "P":
        image = image.convert("RGB")
    if image.mode not in ("L", "RGB", "CMYK"):
        return  # black and white is small
    if image.mode == "CMYK":
        image = ImageChops.invert(image)  # Pillow stores the colors of print upside down
    if resolution > dpi * 1.05:
        size = (max(1, round(side * dpi / resolution)) for side in image.size)
        image = image.resize(tuple(size), Image.Resampling.LANCZOS, reducing_gap=3)
    data = io.BytesIO()
    image.save(data, "JPEG", quality=quality)
    if data.tell() >= len(stored):
        return
    picture.write(data.getvalue(), filter=Name.DCTDecode)
    if indexed:
        picture.ColorSpace = Name.DeviceRGB
    picture.BitsPerComponent = 8
    picture.Width, picture.Height = image.size


def merge_same(document):
    """Keep what the file holds several times, such as a logo on each page, only once."""
    for page in document.pages:
        page.contents_coalesce()
    for _ in range(3):  # a group becomes the same once the pictures in it are
        first, same = {}, {}
        for item in document.objects:
            if isinstance(item, Stream):
                details = {name: value for name, value in item.items() if name != "/Length"}
                key = digest(item.read_raw_bytes()), Dictionary(details).unparse()
                if key in first:
                    same[item.objgen] = first[key]
                else:
                    first[key] = item
        if not same:
            return

        def replace(item):
            if isinstance(item, (Dictionary, Stream)):
                inside = list(item.items())
            elif isinstance(item, Array):
                inside = list(enumerate(item))
            else:
                return
            for name, value in inside:
                if not isinstance(value, pikepdf.Object):
                    continue
                if value.is_indirect:
                    if value.objgen in same:
                        item[name] = same[value.objgen]
                else:
                    replace(value)

        for item in document.objects:
            replace(item)


def compress(source, output, level, limit=None):
    """Shrink pictures; text and drawings stay sharp. A limit tries every level in turn.

    The caller checks the final size: the smallest attempt can still exceed the limit.
    """
    shown = resolutions(source)

    def save(pictures=None):
        with pikepdf.open(source) as document:
            for item in document.objects if pictures else ():
                if not isinstance(item, Stream) or item.get("/Subtype") != Name.Image:
                    continue
                resolution = shown.get(digest(item.read_raw_bytes()))
                if resolution is None or item.get("/ImageMask"):
                    continue
                mask = item.get("/SMask")
                shrink(item, resolution, *pictures)
                if mask is not None and "/Matte" not in mask:
                    shrink(mask, resolution, *pictures)
            for holder, name in ((document.trailer, "/Info"), (document.Root, "/Metadata")):
                if name in holder:
                    del holder[name]
            merge_same(document)
            save_small(document, output)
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

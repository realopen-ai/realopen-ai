"""Rasterize PDFs and text pages with PyMuPDF, Poppler, and Pillow fallbacks."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Optional
from app.services.documents import preview_cache


def _resize_to_jpeg(png_path: Path, max_width: int) -> Optional[bytes]:
    """Resize a PNG to max_width (maintaining aspect ratio) and return JPEG bytes."""
    try:
        from PIL import Image
        import io

        img = Image.open(str(png_path))
        if img.mode in ("RGBA", "LA", "P"):
            # Flatten transparency onto white background for JPEG
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        # Resize maintaining aspect ratio
        w, h = img.size
        if w > max_width:
            new_h = int(h * max_width / w)
            img = img.resize((max_width, new_h), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        data = buf.getvalue()
        preview_cache._log(
            "thumbnail rendered: %dx%d → %dx%d (%d bytes JPEG)",
            w,
            h,
            img.size[0],
            img.size[1],
            len(data),
        )
        return data

    except Exception as e:
        preview_cache._log("Pillow resize failed: %s", e)
        return None


_SLIDE_JPEG_QUALITY = 85


_THUMB_JPEG_QUALITY = 80


def _pil_to_jpeg_bytes(img, max_width: int, quality: int) -> tuple[bytes, int, int]:
    """Flatten to RGB, downscale to max_width, encode as JPEG.

    Returns (jpeg_bytes, width, height).
    """
    from PIL import Image

    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")

    w, h = img.size
    if w > max_width:
        img = img.resize((max_width, int(h * max_width / w)), Image.LANCZOS)

    import io

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue(), img.size[0], img.size[1]


def _render_pdf_pages_with_fitz(
    pdf_path: Path,
    cache_dir: Path,
    max_width: int,
    thumb_width: int,
) -> Optional[list[dict]]:
    """Render every PDF page to slide_NNN.jpg (+ _t thumb) using PyMuPDF.

    Returns a list of {"index", "width", "height"} dicts, or None on failure.
    Runs synchronously — call via asyncio.to_thread().
    """
    try:
        import fitz  # PyMuPDF
        from PIL import Image
    except ImportError as e:
        preview_cache._log("PyMuPDF/Pillow unavailable for rendering: %s", e)
        return None

    pages: list[dict] = []
    try:
        doc = fitz.open(str(pdf_path))
        with doc:
            for page in doc:
                # Scale so the page renders ≈ max_width pixels wide.
                zoom = max_width / max(page.rect.width, 1.0)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

                full, fw, fh = _pil_to_jpeg_bytes(img, max_width, _SLIDE_JPEG_QUALITY)
                thumb, _, _ = _pil_to_jpeg_bytes(img, thumb_width, _THUMB_JPEG_QUALITY)

                i = len(pages) + 1
                (cache_dir / preview_cache.slide_image_name(i)).write_bytes(full)
                (cache_dir / preview_cache.slide_image_name(i, thumb=True)).write_bytes(thumb)
                pages.append({"index": i, "width": fw, "height": fh})
        return pages or None
    except Exception as e:
        preview_cache._log("fitz page rendering failed: %s", e)
        return None


def _render_pdf_pages_with_pdftoppm(
    pdf_path: Path,
    cache_dir: Path,
    max_width: int,
    thumb_width: int,
) -> Optional[list[dict]]:
    """Fallback renderer using poppler's pdftoppm CLI.

    Produces slide_NNN.jpg (+ _t thumb) like the fitz path. Returns the same
    shape, or None if pdftoppm is missing / fails.
    """
    import subprocess

    binary = shutil.which("pdftoppm")
    if not binary:
        preview_cache._log("pdftoppm not found — cannot fall back to poppler rendering")
        return None

    out_dir = Path(tempfile.mkdtemp(prefix="pdftoppm_"))
    try:
        # --scale-to N scales the LONG side to N px; 16:9 decks are wider
        # than tall so this yields ≈ max_width-wide output.
        proc = subprocess.run(
            [
                binary,
                "-jpeg",
                "-jpegopt",
                "quality=90",
                "-scale-to",
                str(max_width),
                str(pdf_path),
                str(out_dir / "page"),
            ],
            capture_output=True,
            timeout=120,
        )
        if proc.returncode != 0:
            preview_cache._log(
                "pdftoppm failed (rc=%d): %s",
                proc.returncode,
                proc.stderr.decode(errors="replace")[:300],
            )
            return None

        # pdftoppm names outputs page-1.jpg, page-01.jpg, page-001.jpg …
        # (zero-padded to the page count). Sort numerically.
        files = sorted(
            out_dir.glob("page-*.jpg"),
            key=lambda p: int(p.name.rsplit("-", 1)[1].split(".")[0]),
        )
        if not files:
            preview_cache._log("pdftoppm produced no pages for %s", pdf_path)
            return None

        pages: list[dict] = []
        for i, f in enumerate(files, start=1):
            try:
                from PIL import Image

                img = Image.open(str(f))
                full, fw, fh = _pil_to_jpeg_bytes(img, max_width, _SLIDE_JPEG_QUALITY)
                thumb, _, _ = _pil_to_jpeg_bytes(img, thumb_width, _THUMB_JPEG_QUALITY)
            except ImportError:
                # No Pillow — serve pdftoppm's own JPEGs as-is, skip thumbs
                # by duplicating the full image as the "thumbnail".
                full = f.read_bytes()
                fw = fh = 0
                thumb = full

            (cache_dir / preview_cache.slide_image_name(i)).write_bytes(full)
            (cache_dir / preview_cache.slide_image_name(i, thumb=True)).write_bytes(thumb)
            pages.append({"index": i, "width": fw, "height": fh})

        return pages
    except Exception as e:
        preview_cache._log("pdftoppm rendering failed: %s", e)
        return None
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)


def can_rasterize_pdf() -> bool:
    """True when at least one PDF rasterizer is available.

    PyMuPDF (fitz) is a bundled pip dependency (preferred); poppler's
    pdftoppm CLI is the fallback. Used to give a friendly 404 detail
    when neither is importable — no LibreOffice involvement.
    """
    try:
        import fitz  # noqa: F401

        return True
    except ImportError:
        return shutil.which("pdftoppm") is not None


_TEXT_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def _load_text_font(size: int):
    """Load a TTF font for the PIL text renderer, with a default fallback."""
    from PIL import ImageFont

    for candidate in _TEXT_FONT_CANDIDATES:
        try:
            if Path(candidate).exists():
                return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    try:
        # Pillow ≥ 10 supports sized default fonts
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _read_text_bytes(buf: bytes) -> str:
    """Decode text-ish bytes (utf-8 first, latin-1 fallback) with a size cap."""
    if len(buf) > 400_000:  # cap at ~400 KB for preview purposes
        buf = buf[:400_000]
    try:
        return buf.decode("utf-8")
    except UnicodeDecodeError:
        return buf.decode("latin-1", errors="replace")


def _paginate_text_lines(
    text: str, chars_per_line: int, lines_per_page: int, max_pages: int
) -> list[list[str]]:
    """Wrap + paginate raw text into screenfuls for the PIL renderer."""
    raw_lines = text.splitlines() or [""]
    # Long lines (CSV rows can be huge) get hard-wrapped.
    wrapped: list[str] = []
    for line in raw_lines:
        line = line.rstrip("\r")
        if len(line) <= chars_per_line:
            wrapped.append(line)
        else:
            for i in range(0, len(line), chars_per_line):
                wrapped.append(line[i : i + chars_per_line])
    pages: list[list[str]] = []
    for i in range(0, len(wrapped), lines_per_page):
        pages.append(wrapped[i : i + lines_per_page])
        if len(pages) >= max_pages:
            break
    return pages or [[""]]


def _render_text_page_image(
    filename: str,
    lines: list[str],
    page_number: int,
    total_pages: int,
    width: int,
) -> "object":
    """Render one 'text document' page as a PIL image (white bg, dark text,
    header bar with the filename + page indicator)."""
    from PIL import Image, ImageDraw

    line_height = 26
    margin_x, margin_top, margin_bottom = 56, 88, 56
    body_font = _load_text_font(17)
    header_font = _load_text_font(15)

    height = margin_top + line_height * len(lines) + margin_bottom
    height = max(height, 420)

    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    # Header band (subtle gray) with filename + page x/y
    draw.rectangle([0, 0, width, 64], fill=(245, 246, 248))
    draw.line([0, 64, width, 64], fill=(210, 214, 220), width=1)

    title = filename if len(filename) <= 70 else filename[:67] + "…"
    draw.text((margin_x, 22), title, font=header_font, fill=(55, 60, 70))
    page_label = f"page {page_number}/{total_pages}"
    pl_w = draw.textlength(page_label, font=header_font)
    draw.text(
        (width - margin_x - pl_w, 22),
        page_label,
        font=header_font,
        fill=(120, 126, 138),
    )

    y = margin_top
    for line in lines:
        # Render tabs as visible spacing, strip control chars
        safe = line.replace("\t", "    ")
        safe = "".join(ch for ch in safe if ch == " " or ch.isprintable())
        draw.text((margin_x, y), safe[:400], font=body_font, fill=(24, 26, 32))
        y += line_height

    return img


def _render_text_pages_sync(
    source_path: Path,
    cache_dir: Path,
    max_width: int,
    thumb_width: int,
) -> Optional[list[dict]]:
    """PIL-render a text-ish file (txt/md/csv/tsv) into page JPEGs.

    Returns the same page dict shape as the PDF rasterizers, or None on
    failure. Runs synchronously — call via asyncio.to_thread().
    """
    try:
        text = _read_text_bytes(source_path.read_bytes())
        pages = _paginate_text_lines(text, chars_per_line=96, lines_per_page=34, max_pages=20)
        rendered: list[dict] = []
        for i, lines in enumerate(pages, start=1):
            img = _render_text_page_image(source_path.name, lines, i, len(pages), 1000)
            full, fw, fh = _pil_to_jpeg_bytes(img, max_width, _SLIDE_JPEG_QUALITY)
            thumb, _, _ = _pil_to_jpeg_bytes(img, thumb_width, _THUMB_JPEG_QUALITY)
            (cache_dir / preview_cache.slide_image_name(i)).write_bytes(full)
            (cache_dir / preview_cache.slide_image_name(i, thumb=True)).write_bytes(thumb)
            rendered.append({"index": i, "width": fw, "height": fh})
        return rendered or None
    except Exception as e:
        preview_cache._log("PIL text page rendering failed for %s: %s", source_path.name, e)
        return None


def _render_pdf_first_page_sync(pdf_path: Path, max_width: int):
    """Render ONLY page 1 of a PDF as a PIL image (cheap card thumbnails)."""
    try:
        import fitz  # PyMuPDF
        from PIL import Image
    except ImportError as e:
        preview_cache._log("PyMuPDF/Pillow unavailable for first-page render: %s", e)
        return None
    try:
        doc = fitz.open(str(pdf_path))
        with doc:
            if doc.page_count < 1:
                return None
            page = doc[0]
            zoom = max_width / max(page.rect.width, 1.0)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as e:
        preview_cache._log("fitz first-page render failed for %s: %s", pdf_path, e)
        return None


def _first_page_image_sync(pdf_path: Path, max_width: int):
    """Page-1 PIL image via fitz, falling back to pdftoppm."""
    img = _render_pdf_first_page_sync(pdf_path, max_width)
    if img is not None:
        return img
    # pdftoppm fallback (renders page 1 only with -f/-l)
    import subprocess
    import tempfile

    binary = shutil.which("pdftoppm")
    if not binary:
        return None
    out_dir = Path(tempfile.mkdtemp(prefix="doc_thumb_"))
    try:
        proc = subprocess.run(
            [
                binary,
                "-jpeg",
                "-f",
                "1",
                "-l",
                "1",
                "-scale-to",
                str(max_width),
                str(pdf_path),
                str(out_dir / "page"),
            ],
            capture_output=True,
            timeout=60,
        )
        files = sorted(out_dir.glob("page-*.jpg"))
        if proc.returncode != 0 or not files:
            return None
        from PIL import Image

        return Image.open(str(files[0])).convert("RGB")
    except Exception as e:
        preview_cache._log("pdftoppm first-page fallback failed: %s", e)
        return None
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)

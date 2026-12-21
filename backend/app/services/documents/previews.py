"""Orchestrate document thumbnails and page previews using conversion and rendering services."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Optional
from app.services.documents import libreoffice, preview_cache, rendering


async def render_pptx_thumbnail(
    pptx_path: Path,
    max_width: int = 400,
) -> Optional[bytes]:
    """Render the first slide of a PPTX as a JPEG thumbnail.

    Uses LibreOffice to convert PPTX to PNG, then Pillow to resize to JPEG.
    Returns JPEG bytes, or None if unavailable/failed.
    """
    if not libreoffice.is_available():
        preview_cache._log("LibreOffice not available — cannot render thumbnail")
        return None

    pptx_path = preview_cache._checked_file(pptx_path)
    if not pptx_path.exists():
        preview_cache._log("PPTX file not found: %s", pptx_path)
        return None

    async with libreoffice._so_lock:
        # Create a temp output dir for the PNG
        out_dir = Path(tempfile.mkdtemp(prefix="lo_thumb_"))
        try:
            # Convert PPTX to PNG (soffice renders the first slide as PNG)
            rc, stdout, stderr = await libreoffice._run_soffice(
                ["--convert-to", "png", "--outdir", str(out_dir), str(pptx_path)]
            )

            if rc != 0:
                preview_cache._log("soffice conversion failed (rc=%d)", rc)
                preview_cache._log("stderr: %s", stderr.strip()[:1000])
                await libreoffice._diagnose_soffice_failure()
                return None

            # Find the output PNG
            stem = pptx_path.stem
            png_path = out_dir / f"{stem}.png"
            if not png_path.exists():
                pngs = list(out_dir.glob("*.png"))
                if not pngs:
                    preview_cache._log("no PNG output found in %s", out_dir)
                    return None
                png_path = pngs[0]

            # Resize with Pillow and convert to JPEG
            try:
                from PIL import Image  # noqa: F401
            except ImportError:
                preview_cache._log("Pillow not installed — returning raw PNG")
                return png_path.read_bytes()

            return await asyncio.to_thread(rendering._resize_to_jpeg, png_path, max_width)

        finally:
            shutil.rmtree(out_dir, ignore_errors=True)


async def generate_and_cache_thumbnail(
    pptx_path: Path,
    thumb_path: Path,
    max_width: int = 400,
) -> Optional[Path]:
    """Generate a thumbnail and cache it to disk.

    Args:
        pptx_path: Source PPTX file
        thumb_path: Where to save the JPEG thumbnail
        max_width: Maximum thumbnail width

    Returns:
        Path to the saved thumbnail, or None if generation failed.
    """
    thumb_path = preview_cache._checked_file(thumb_path)
    jpeg_bytes = await render_pptx_thumbnail(pptx_path, max_width)
    if not jpeg_bytes:
        return None

    try:
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        thumb_path.write_bytes(jpeg_bytes)
        preview_cache._log("thumbnail cached: %s (%d bytes)", thumb_path.name, len(jpeg_bytes))
        return thumb_path
    except Exception as e:
        preview_cache._log("failed to cache thumbnail: %s", e)
        return None


def extract_pptx_speaker_notes(
    pptx_path: Path,
    expected_count: Optional[int] = None,
) -> list[str]:
    """Extract per-slide speaker-notes text from a PPTX.

    Returns one string per slide, in slide order — ``""`` for slides that
    carry no notes. Uses python-pptx (the same library the pptx_gen service
    already depends on) with a lazy import, and NEVER raises: on any failure
    (missing library, unreadable/corrupt file) it returns ``[]`` so the
    slide viewer simply degrades to "no notes available".

    If ``expected_count`` is given (e.g. the number of rendered PDF pages),
    the list is padded with "" / truncated so it always aligns 1:1 with the
    rendered slides.
    """
    try:
        from pptx import Presentation
    except ImportError as e:
        preview_cache._log("python-pptx unavailable for notes extraction: %s", e)
        return []

    notes: list[str] = []
    try:
        prs = Presentation(str(pptx_path))
        for slide in prs.slides:
            text = ""
            if slide.has_notes_slide:
                # notes_text_frame.text joins paragraphs with \n already.
                text = (slide.notes_slide.notes_text_frame.text or "").strip()
            notes.append(text)
    except Exception as e:
        preview_cache._log("speaker-notes extraction failed (%s): %s", pptx_path.name, e)
        return []

    if expected_count is not None:
        if len(notes) < expected_count:
            notes.extend([""] * (expected_count - len(notes)))
        elif len(notes) > expected_count:
            notes = notes[:expected_count]
    return notes


async def convert_pptx_to_slide_images(
    pptx_path: Path,
    cache_dir: Optional[Path] = None,
    max_width: int = preview_cache.SLIDE_MAX_WIDTH,
    thumb_width: int = preview_cache.SLIDE_THUMB_WIDTH,
    force: bool = False,
) -> Optional[dict]:
    """Render every slide of a PPTX as JPEG images (full + thumbnail).

    Pipeline: PPTX → PDF (LibreOffice, cached next to the PPTX) → per-page
    JPEGs (PyMuPDF primary, pdftoppm fallback) → manifest.json (which also
    embeds the per-slide speaker notes extracted from the PPTX).

    A fresh cache is written to {cache_dir}; any previous partial cache is
    wiped first so the directory never mixes generations.

    Returns the manifest dict on success, or None on failure (missing
    PPTX, LibreOffice unavailable, conversion error, zero pages).
    """
    pptx_path = preview_cache._checked_file(pptx_path)
    if not pptx_path.exists():
        preview_cache._log("PPTX file not found: %s", pptx_path)
        return None

    cache_dir = preview_cache._checked_cache(cache_dir or preview_cache.slides_cache_dir(pptx_path))

    # Serve from cache when still fresh (unless forced).
    if not force and preview_cache.is_slide_cache_valid(pptx_path, cache_dir):
        manifest = preview_cache.read_slides_manifest(cache_dir)
        if manifest is not None:
            return manifest

    # Fresh generation — start from an empty cache dir.
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: PPTX → PDF. Drop a stale cached PDF first so a regenerated
    # PPTX never shows old slides.
    pdf_path = preview_cache._checked_file(pptx_path.with_suffix(".pdf"))
    try:
        if pdf_path.exists() and pdf_path.stat().st_mtime < pptx_path.stat().st_mtime:
            pdf_path.unlink()
            preview_cache._log("dropped stale cached PDF (older than PPTX): %s", pdf_path.name)
    except OSError:
        pass

    if not pdf_path.exists():
        converted = await libreoffice.convert_pptx_to_pdf(pptx_path)
        if converted is None or not converted.exists():
            preview_cache._log("PPTX→PDF failed — cannot render slides")
            return None
        pdf_path = converted

    # Step 2: PDF → per-page JPEGs (try fitz, fall back to pdftoppm).
    pages = await asyncio.to_thread(
        rendering._render_pdf_pages_with_fitz, pdf_path, cache_dir, max_width, thumb_width
    )
    if pages is None:
        preview_cache._log("fitz renderer failed — falling back to pdftoppm")
        pages = await asyncio.to_thread(
            rendering._render_pdf_pages_with_pdftoppm,
            pdf_path,
            cache_dir,
            max_width,
            thumb_width,
        )
    if not pages:
        preview_cache._log("no slide images rendered for %s", pptx_path.name)
        return None

    # Step 3: extract per-slide speaker notes from the PPTX itself (cheap,
    # python-pptx only) so the manifest carries the full viewing payload.
    notes = await asyncio.to_thread(extract_pptx_speaker_notes, pptx_path, len(pages))

    manifest = await asyncio.to_thread(
        preview_cache._write_slides_manifest, cache_dir, pptx_path, pages, notes
    )
    preview_cache._log(
        "slide images rendered: %s → %d slides in %s",
        pptx_path.name,
        manifest["count"],
        cache_dir.name,
    )
    return manifest


async def _rasterize_pdf_into_cache(
    pdf_path: Path,
    source_path: Path,
    cache_dir: Path,
    max_width: int,
    thumb_width: int,
) -> Optional[dict]:
    """Shared render core: PDF → per-page JPEGs + manifest in cache_dir.

    Used by both the PDF and DOCX paths of the generic viewer. Speaker
    notes are PPTX-only, so the manifest's notes list is all "".
    Returns the manifest dict, or None when no rasterizer worked.
    """
    pages = await asyncio.to_thread(
        rendering._render_pdf_pages_with_fitz, pdf_path, cache_dir, max_width, thumb_width
    )
    if pages is None:
        preview_cache._log("fitz renderer failed — falling back to pdftoppm")
        pages = await asyncio.to_thread(
            rendering._render_pdf_pages_with_pdftoppm,
            pdf_path,
            cache_dir,
            max_width,
            thumb_width,
        )
    if not pages:
        preview_cache._log("no page images rendered for %s", source_path.name)
        return None

    manifest = await asyncio.to_thread(
        preview_cache._write_slides_manifest, cache_dir, source_path, pages, None
    )
    return manifest


async def convert_document_to_page_images(
    source_path: Path,
    cache_dir: Optional[Path] = None,
    max_width: int = preview_cache.SLIDE_MAX_WIDTH,
    thumb_width: int = preview_cache.SLIDE_THUMB_WIDTH,
    force: bool = False,
) -> Optional[dict]:
    """Render every page of a PDF/DOCX/XLSX/PPTX as JPEG images (full + thumb).

    Format-generic entry point for the in-app document viewer. Dispatches
    on the file extension:

      - .pptx → the dedicated PPTX pipeline (soffice → PDF next to the
        source, per-slide speaker notes in the manifest).
      - .pdf  → rasterize directly (PyMuPDF / pdftoppm). No LibreOffice.
      - .docx → soffice converts to PDF *inside the cache dir*, then
        rasterizes. Requires LibreOffice.
      - .xlsx → identical to .docx: soffice converts the workbook to PDF
        inside the cache dir (honoring the workbook's print setup — the
        excel_gen service writes landscape/fit-to-width/repeat-header
        print settings), then rasterizes. Requires LibreOffice.

    Cache layout + manifest format are identical to the PPTX pipeline
    ({stem}_slides/ with slide_NNN.jpg + slide_NNN_t.jpg + manifest.json),
    invalidated automatically when the source file's mtime/size changes.

    Returns the manifest dict on success, or None on failure (missing
    source, unsupported format, unavailable converter/rasterizer, or a
    conversion/render error).
    """
    source_path = preview_cache._checked_file(source_path)
    if not source_path.exists():
        preview_cache._log("source file not found: %s", source_path)
        return None

    fmt = preview_cache.viewer_format_of(source_path)
    if fmt is None:
        preview_cache._log("unsupported viewer format: %s", source_path.name)
        return None

    # PPTX keeps its specialized pipeline (speaker notes + cached PDF
    # next to the source for the /pdf endpoint). Call it exactly like
    # the old endpoint did (max_width/thumb_width/force stay defaulted).
    if fmt == "pptx":
        return await convert_pptx_to_slide_images(source_path, cache_dir)

    cache_dir = preview_cache._checked_cache(
        cache_dir or preview_cache.viewer_cache_dir(source_path)
    )

    # Serve from cache when still fresh (unless forced).
    if not force and preview_cache.is_slide_cache_valid(source_path, cache_dir):
        manifest = preview_cache.read_slides_manifest(cache_dir)
        if manifest is not None:
            return manifest

    # Fresh generation — start from an empty cache dir. (For DOCX this
    # also drops the previous embedded {id}.pdf conversion.)
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    if fmt == "pdf":
        pdf_path = source_path
    else:  # docx / xlsx — same soffice → PDF-in-cache pipeline
        pdf_path = await libreoffice._convert_office_to_pdf_in_cache(source_path, cache_dir)
        if pdf_path is None:
            preview_cache._log("%s→PDF failed — cannot render pages", fmt.upper())
            return None

    manifest = await _rasterize_pdf_into_cache(
        pdf_path, source_path, cache_dir, max_width, thumb_width
    )
    if manifest is None:
        return None

    preview_cache._log(
        "page images rendered: %s → %d pages in %s",
        source_path.name,
        manifest["count"],
        cache_dir.name,
    )
    return manifest


async def render_document_thumbnail(
    source_path: Path,
    cache_dir: Optional[Path] = None,
    max_width: int = 480,
) -> Optional[bytes]:
    """Render a CARD thumbnail (first page) for any RAG document.

    Lightweight by design: renders only page 1 (never the whole document),
    caches it at {cache_dir}/thumb.jpg, and reuses an existing full-page
    render's slide_001_t.jpg when present. Returns JPEG bytes, or None when
    the format is unsupported / conversion fails (frontend falls back to a
    file-type icon).
    """
    fmt = preview_cache.document_preview_format(source_path)
    if fmt is None or not source_path.exists():
        return None

    cache_dir = cache_dir or preview_cache.document_preview_cache_dir(source_path)

    # Reuse a fresh full-render thumbnail when the pages cache is valid.
    if preview_cache.is_slide_cache_valid(source_path, cache_dir):
        first_thumb = cache_dir / preview_cache.slide_image_name(1, thumb=True)
        if first_thumb.is_file():
            return first_thumb.read_bytes()

    thumb_path = cache_dir / "thumb.jpg"
    if preview_cache._thumb_is_fresh(source_path, thumb_path):
        return thumb_path.read_bytes()

    try:
        cache_dir.mkdir(parents=True, exist_ok=True)

        img = None
        if fmt == "pdf":
            img = await asyncio.to_thread(rendering._first_page_image_sync, source_path, max_width)
        elif fmt in preview_cache._TEXT_PREVIEW_FORMATS:
            # LibreOffice renders text files beautifully (Writer/Calc);
            # fall back to the PIL text renderer when soffice is missing
            # or refuses the format.
            if libreoffice.is_available():
                pdf_path = await libreoffice._convert_office_to_pdf_in_cache(source_path, cache_dir)
                if pdf_path is not None:
                    img = await asyncio.to_thread(
                        rendering._first_page_image_sync, pdf_path, max_width
                    )
            if img is None:
                text = rendering._read_text_bytes(source_path.read_bytes())
                first_page = rendering._paginate_text_lines(
                    text, chars_per_line=96, lines_per_page=22, max_pages=1
                )
                if first_page:
                    img = await asyncio.to_thread(
                        rendering._render_text_page_image,
                        source_path.name,
                        first_page[0],
                        1,
                        1,
                        1000,
                    )
        else:  # office documents (docx/doc/xlsx/xls/pptx/ppt)
            if not libreoffice.is_available():
                preview_cache._log(
                    "LibreOffice unavailable — no thumbnail for %s", source_path.name
                )
                return None
            pdf_path = await libreoffice._convert_office_to_pdf_in_cache(source_path, cache_dir)
            if pdf_path is None:
                return None
            img = await asyncio.to_thread(rendering._first_page_image_sync, pdf_path, max_width)

        if img is None:
            return None

        thumb_bytes, _, _ = await asyncio.to_thread(
            rendering._pil_to_jpeg_bytes, img, max_width, rendering._THUMB_JPEG_QUALITY
        )
        thumb_path.write_bytes(thumb_bytes)
        preview_cache._log(
            "document thumbnail rendered: %s (%d bytes)",
            source_path.name,
            len(thumb_bytes),
        )
        return thumb_bytes
    except Exception as e:
        preview_cache._log("document thumbnail failed for %s: %s", source_path.name, e)
        return None


async def render_document_pages(
    source_path: Path,
    cache_dir: Optional[Path] = None,
    max_width: int = preview_cache.SLIDE_MAX_WIDTH,
    thumb_width: int = preview_cache.SLIDE_THUMB_WIDTH,
    force: bool = False,
) -> Optional[dict]:
    """Render EVERY page of any RAG document as JPEGs + manifest.

    Same contract as convert_document_to_page_images (manifest dict on
    success, None on failure), but accepts the full documents-extension
    universe including legacy .doc/.xls/.ppt and plain text formats.
    Used by the document detail modal's preview pane.
    """
    fmt = preview_cache.document_preview_format(source_path)
    if fmt is None or not source_path.exists():
        preview_cache._log("document pages: unsupported/missing source %s", source_path.name)
        return None

    cache_dir = cache_dir or preview_cache.document_preview_cache_dir(source_path)

    # Serve from cache when still fresh (unless forced).
    if not force and preview_cache.is_slide_cache_valid(source_path, cache_dir):
        manifest = preview_cache.read_slides_manifest(cache_dir)
        if manifest is not None:
            return manifest

    # Fresh generation — start from an empty cache dir (drops stale thumbs
    # and any previous soffice PDF conversion).
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    if fmt == "pdf":
        pdf_path = source_path
    elif fmt in preview_cache._TEXT_PREVIEW_FORMATS:
        pdf_path = None
        if libreoffice.is_available():
            pdf_path = await libreoffice._convert_office_to_pdf_in_cache(source_path, cache_dir)
        if pdf_path is None:
            # PIL text pages — always works, no external tools.
            pages = await asyncio.to_thread(
                rendering._render_text_pages_sync, source_path, cache_dir, max_width, thumb_width
            )
            if pages is None:
                return None
            manifest = await asyncio.to_thread(
                preview_cache._write_slides_manifest, cache_dir, source_path, pages, None
            )
            preview_cache._log(
                "text pages rendered: %s → %d pages (PIL)",
                source_path.name,
                manifest["count"],
            )
            return manifest
    else:  # office documents
        if not libreoffice.is_available():
            preview_cache._log("LibreOffice unavailable — no page preview for %s", source_path.name)
            return None
        pdf_path = await libreoffice._convert_office_to_pdf_in_cache(source_path, cache_dir)
        if pdf_path is None:
            preview_cache._log("%s→PDF failed — cannot render document pages", fmt.upper())
            return None

    # PDF (native or soffice-produced) → per-page JPEGs.
    pages = await asyncio.to_thread(
        rendering._render_pdf_pages_with_fitz, pdf_path, cache_dir, max_width, thumb_width
    )
    if pages is None:
        preview_cache._log("fitz renderer failed — falling back to pdftoppm")
        pages = await asyncio.to_thread(
            rendering._render_pdf_pages_with_pdftoppm, pdf_path, cache_dir, max_width, thumb_width
        )
    if not pages:
        preview_cache._log("no page images rendered for %s", source_path.name)
        return None

    manifest = await asyncio.to_thread(
        preview_cache._write_slides_manifest, cache_dir, source_path, pages, None
    )
    preview_cache._log(
        "document pages rendered: %s → %d pages in %s",
        source_path.name,
        manifest["count"],
        cache_dir.name,
    )
    return manifest

"""Document preview cache paths, manifest validation, and shared render settings."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional


logger = logging.getLogger(__name__)


def _log(msg: str, *args) -> None:
    try:
        formatted = msg % args if args else msg
    except (TypeError, ValueError):
        formatted = f"{msg} {args}"
    print(f"[libreoffice] {formatted}", flush=True)


SLIDES_MANIFEST_VERSION = 2


SLIDE_MAX_WIDTH = 1600


SLIDE_THUMB_WIDTH = 360


def _checked_file(path: Path) -> Path:
    """Reject redirected inputs/outputs, without constraining internal temp dirs."""
    from app.services.safe_paths import confined_path

    return confined_path(path.parent, path.name)


def _checked_cache(path: Path) -> Path:
    path = _checked_file(path)
    if path.exists():
        for entry in path.iterdir():
            _checked_file(entry)
    return path


def slides_cache_dir(pptx_path: Path) -> Path:
    """Directory where per-slide renders for a PPTX are cached.

    E.g. data/reports/abc.pptx → data/reports/abc_slides/
    """
    return pptx_path.parent / f"{pptx_path.stem}_slides"


def slide_image_name(index: int, thumb: bool = False) -> str:
    """Filename for a slide render (1-based index)."""
    return f"slide_{index:03d}{'_t' if thumb else ''}.jpg"


def read_slides_manifest(cache_dir: Path) -> Optional[dict]:
    """Read and validate manifest.json from a slide cache dir.

    Returns the parsed manifest dict, or None if missing/corrupt/too old.
    """
    manifest_path = _checked_file(_checked_cache(cache_dir) / "manifest.json")
    if not manifest_path.exists():
        return None
    try:
        import json

        data = json.loads(manifest_path.read_text())
        if (
            not isinstance(data, dict)
            or data.get("version") != SLIDES_MANIFEST_VERSION
            or not isinstance(data.get("count"), int)
            or data["count"] < 1
        ):
            return None
        return data
    except Exception as e:
        _log("slides manifest unreadable (%s): %s", manifest_path, e)
        return None


def is_slide_cache_valid(pptx_path: Path, cache_dir: Optional[Path] = None) -> bool:
    """Check whether the on-disk slide render cache is fresh and complete.

    Pure filesystem check — no LibreOffice involvement. Valid when:
      - manifest.json exists, parses, and is the current version
      - the recorded source mtime+size match the PPTX on disk
      - every full-size AND thumbnail image file exists
    """
    pptx_path = _checked_file(pptx_path)
    if not pptx_path.exists():
        return False
    cache_dir = _checked_cache(cache_dir or slides_cache_dir(pptx_path))

    manifest = read_slides_manifest(cache_dir)
    if manifest is None:
        return False

    try:
        src_stat = pptx_path.stat()
        if manifest.get("source_mtime") != src_stat.st_mtime:
            return False
        if manifest.get("source_size") != src_stat.st_size:
            return False
    except OSError:
        return False

    for i in range(1, manifest["count"] + 1):
        if not (cache_dir / slide_image_name(i)).is_file():
            return False
        if not (cache_dir / slide_image_name(i, thumb=True)).is_file():
            return False
    return True


def _write_slides_manifest(
    cache_dir: Path,
    pptx_path: Path,
    pages: list[dict],
    notes: Optional[list[str]] = None,
) -> dict:
    """Persist manifest.json describing a fresh slide render cache.

    ``notes`` (per-slide speaker notes, aligned with ``pages``) is padded or
    truncated to ``len(pages)`` so it always aligns 1:1 with the renders.
    """
    import json
    import time

    src_stat = pptx_path.stat()
    first = pages[0]
    slide_notes = list(notes or [])
    if len(slide_notes) < len(pages):
        slide_notes.extend([""] * (len(pages) - len(slide_notes)))
    elif len(slide_notes) > len(pages):
        slide_notes = slide_notes[: len(pages)]
    manifest = {
        "version": SLIDES_MANIFEST_VERSION,
        "count": len(pages),
        "width": first.get("width") or 0,
        "height": first.get("height") or 0,
        "notes": slide_notes,
        "source_mtime": src_stat.st_mtime,
        "source_size": src_stat.st_size,
        "generated_at": time.time(),
    }
    (cache_dir / "manifest.json").write_text(json.dumps(manifest))
    return manifest


VIEWER_SUPPORTED_FORMATS = ("pptx", "pdf", "docx", "xlsx")


def viewer_format_of(source_path: Path) -> Optional[str]:
    """Normalized viewer format for a source file ("pptx"/"pdf"/"docx"/"xlsx")."""
    suffix = source_path.suffix.lower().lstrip(".")
    return suffix if suffix in VIEWER_SUPPORTED_FORMATS else None


def viewer_cache_dir(source_path: Path) -> Path:
    """Directory where per-page renders for any viewer file are cached.

    Same convention as the PPTX pipeline: {stem}_slides next to the file
    (e.g. data/reports/abc.pdf → data/reports/abc_slides/).
    """
    return slides_cache_dir(source_path)


DOCUMENT_PREVIEW_FORMATS = {
    "pdf",
    "docx",
    "doc",
    "xlsx",
    "xls",
    "pptx",
    "ppt",
    "docm",
    "odt",
    "rtf",
    "xlsm",
    "ods",
    "pptm",
    "odp",
    "txt",
    "md",
    "markdown",
    "csv",
    "tsv",
}


_TEXT_PREVIEW_FORMATS = {"txt", "md", "markdown", "csv", "tsv"}


def document_preview_format(source_path: Path) -> Optional[str]:
    """Normalized preview format for a RAG document (any accepted ext)."""
    suffix = source_path.suffix.lower().lstrip(".")
    return suffix if suffix in DOCUMENT_PREVIEW_FORMATS else None


def document_preview_cache_dir(source_path: Path) -> Path:
    """Cache dir for a document's page renders — {stem}_pages next to it."""
    return source_path.parent / f"{source_path.stem}_pages"


def _thumb_is_fresh(source_path: Path, thumb_path: Path) -> bool:
    """A thumbnail is fresh when it's newer than the source file."""
    try:
        return thumb_path.exists() and thumb_path.stat().st_mtime >= source_path.stat().st_mtime
    except OSError:
        return False

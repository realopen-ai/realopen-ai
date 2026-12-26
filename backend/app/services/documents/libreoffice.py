"""Discover and run local LibreOffice conversions with one shared conversion lock."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional
from app.config import settings
from app.services.documents import preview_cache


# One lock for all conversions, including thumbnail requests from previews.
_so_lock = asyncio.Lock()


# Bound conversions so corrupt documents cannot block the backend indefinitely.
_SOFFICE_TIMEOUT = 60


_SOFFICE_PATH = "/usr/lib/libreoffice/program/soffice"


_SOFFICE_BIN = "/usr/lib/libreoffice/program/soffice.bin"


def is_available() -> bool:
    """Check if LibreOffice (soffice) is installed."""
    return _find_soffice() is not None


# Installations that answered. On a busy computer a later check can take too
# long, and LibreOffice must not seem to be missing then.
_answered: set[tuple] = set()


@lru_cache(maxsize=32)
def _probe_soffice_version(binary: str, signature: tuple) -> bool:
    """Cache a bounded health check, invalidated by file changes or after 30s."""
    try:
        result = subprocess.run(
            [binary, "--headless", "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            check=False,
        )
        return result.returncode == 0 and "LibreOffice" in result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _usable_soffice(path: Path) -> bool:
    try:
        if not path.is_file() or not os.access(path, os.X_OK):
            return False
        stat = path.stat()
        file = (str(path), stat.st_ino, stat.st_mtime_ns, stat.st_size)
        if file in _answered:
            return True
        if _probe_soffice_version(str(path), (*file[1:], int(time.monotonic() // 30))):
            _answered.add(file)
            return True
        return False
    except OSError:
        return False


def _find_soffice() -> Optional[str]:
    """Prefer the current managed macOS app and skip broken executable wrappers."""
    candidates = []
    if sys.platform == "darwin":
        candidates.extend(
            [
                settings.get_data_dir() / "native/apps/LibreOffice.app/Contents/MacOS/soffice",
                Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
                Path.home() / "Applications/LibreOffice.app/Contents/MacOS/soffice",
            ]
        )
    candidates.append(Path(_SOFFICE_PATH))
    binary = shutil.which("soffice")
    if binary:
        candidates.append(Path(binary))
    if sys.platform == "win32":
        candidates.append(Path("C:/Program Files/LibreOffice/program/soffice.exe"))
    return next((str(path) for path in dict.fromkeys(candidates) if _usable_soffice(path)), None)


# Uploaded files come from anywhere: LibreOffice must never run their macros.
_NO_MACROS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
</oor:items>
"""


def _write_profile(profile_dir: str) -> None:
    user = Path(profile_dir) / "user"
    user.mkdir()
    (user / "registrymodifications.xcu").write_text(_NO_MACROS, encoding="utf-8")


async def _run_soffice(
    args: list[str],
    timeout: int = _SOFFICE_TIMEOUT,
) -> tuple[int, str, str]:
    """Run a soffice command. Returns (returncode, stdout, stderr).

    Use the discovered platform launcher. On Linux the wrapper supplies runtime
    paths; on macOS the selected application bundle resolves its own resources.
    Discovery health checks run in a thread so they do not block the event loop.
    """
    soffice = await asyncio.to_thread(_find_soffice)
    if not soffice:
        return -1, "", "LibreOffice (soffice) not found"

    profile_dir = tempfile.mkdtemp(prefix="lo_profile_")

    try:
        _write_profile(profile_dir)
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            "--nodefault",
            "--nolockcheck",
            "--nologo",
            f"-env:UserInstallation=file://{profile_dir}",
        ] + args

        preview_cache._log("running: %s ... %s", " ".join(cmd[:3]), " ".join(args))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "HOME": profile_dir},
            start_new_session=os.name != "nt",
        )

        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            preview_cache._log("soffice timed out after %ds", timeout)
            return -1, "", f"Timeout after {timeout}s"
        finally:
            # Also when the request was stopped: it would go on without anyone waiting.
            if proc.returncode is None:
                _kill(proc)
                await proc.wait()

        rc = proc.returncode
        out = stdout.decode(errors="replace") if stdout else ""
        err = stderr.decode(errors="replace") if stderr else ""
        return rc, out, err

    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def _kill(proc: asyncio.subprocess.Process) -> None:
    """End LibreOffice with the programs it started: on Linux, soffice is a launcher."""
    try:
        if os.name == "nt":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


async def _diagnose_soffice_failure() -> None:
    """Run diagnostic checks when soffice fails."""
    preview_cache._log("=== running diagnostics ===")

    # Check 1: soffice --version
    rc, out, err = await _run_soffice(["--version"], timeout=15)
    if rc == 0:
        preview_cache._log("soffice --version OK: %s", out.strip()[:100])
    else:
        preview_cache._log("soffice --version FAILED (rc=%d): %s", rc, err.strip()[:500])

    # Check 2: fonts
    for d in [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]:
        if d.exists():
            fonts = list(d.rglob("*.ttf")) + list(d.rglob("*.otf"))
            preview_cache._log("%s — %d font files", d, len(fonts))

    # Check 3: fontconfig
    if Path("/etc/fonts/fonts.conf").exists():
        preview_cache._log("/etc/fonts/fonts.conf exists (fontconfig OK)")

    # Check 4: shared libraries
    if Path(_SOFFICE_BIN).exists():
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                ["ldd", _SOFFICE_BIN],
                capture_output=True,
                text=True,
                timeout=10,
            )
            missing = [i for i in result.stdout.split("\n") if "not found" in i]
            if missing:
                preview_cache._log("MISSING LIBRARIES:")
                for m in missing:
                    preview_cache._log("  %s", m.strip())
            else:
                preview_cache._log("all shared libraries resolved")
        except Exception as e:
            preview_cache._log("could not run ldd: %s", e)

    preview_cache._log("=== diagnostics complete ===")


async def convert_pptx_to_pdf(pptx_path: Path) -> Optional[Path]:
    """Convert a PPTX file to PDF using LibreOffice.

    The output PDF is saved next to the input file with a .pdf extension.

    Returns:
        Path to the generated PDF, or None if conversion failed.
    """
    if not is_available():
        preview_cache._log("LibreOffice not available — cannot convert to PDF")
        return None

    pptx_path = preview_cache._checked_file(pptx_path)
    pdf_path = preview_cache._checked_file(pptx_path.with_suffix(".pdf"))
    if not pptx_path.exists():
        preview_cache._log("PPTX file not found: %s", pptx_path)
        return None

    out_dir = pptx_path.parent

    async with _so_lock:
        rc, _, stderr = await _run_soffice(
            ["--convert-to", "pdf", "--outdir", str(out_dir), str(pptx_path)]
        )

        if rc != 0:
            preview_cache._log("soffice PDF conversion failed (rc=%d): %s", rc, stderr[:200])
            return None

        pdf_path = preview_cache._checked_file(out_dir / f"{pptx_path.stem}.pdf")
        if not pdf_path.exists():
            preview_cache._log("PDF output not found: %s", pdf_path)
            return None

        preview_cache._log("PDF generated: %s (%d bytes)", pdf_path.name, pdf_path.stat().st_size)
        return pdf_path


async def clean_pptx_with_libreoffice(pptx_path: Path) -> bool:
    """Clean/repair a PPTX file by opening it in LibreOffice and re-saving.

    python-pptx generates valid OOXML, but when using slide duplication
    (deep-copying template slides), the result can have issues that
    PowerPoint flags as "needs repair": duplicate shape IDsd, dangling
    relationship references, malformed XML elements, etc.

    LibreOffice's OOXML writer validates everything and produces a clean,
    PowerPoint-compatible file. This function:
      1. Opens the PPTX in LibreOffice headless
      2. Saves it as PPTX to a temp directory
      3. Replaces the original file with the cleaned version

    Returns True if the file was cleaned successfully, False otherwise.
    The original file is preserved if cleaning fails.
    """
    if not is_available():
        preview_cache._log("LibreOffice not available — skipping PPTX cleaning")
        return False

    if not pptx_path.exists():
        preview_cache._log("PPTX file not found: %s", pptx_path)
        return False

    async with _so_lock:
        out_dir = Path(tempfile.mkdtemp(prefix="lo_clean_"))
        try:
            # Convert PPTX → PPTX (LibreOffice opens, validates, re-saves)
            rc, stdout, stderr = await _run_soffice(
                ["--convert-to", "pptx", "--outdir", str(out_dir), str(pptx_path)]
            )

            if rc != 0:
                preview_cache._log("PPTX cleaning failed (rc=%d): %s", rc, stderr.strip()[:300])
                return False

            # Find the cleaned output
            cleaned_path = out_dir / f"{pptx_path.stem}.pptx"
            if not cleaned_path.exists():
                preview_cache._log("cleaned PPTX not found in %s", out_dir)
                return False

            # Replace the original with the cleaned version
            original_size = pptx_path.stat().st_size
            cleaned_size = cleaned_path.stat().st_size
            shutil.move(str(cleaned_path), str(pptx_path))

            preview_cache._log(
                "PPTX cleaned: %s (%d → %d bytes, %s diff)",
                pptx_path.name,
                original_size,
                cleaned_size,
                (
                    f"+{cleaned_size - original_size}"
                    if cleaned_size > original_size
                    else f"{cleaned_size - original_size}"
                ),
            )
            return True

        finally:
            shutil.rmtree(out_dir, ignore_errors=True)


async def _convert_office_to_pdf_in_cache(source_path: Path, cache_dir: Path) -> Optional[Path]:
    """Convert a DOCX/XLSX → PDF *inside the cache dir* using LibreOffice.

    The output lands at {cache_dir}/{stem}.pdf — deliberately NOT next
    to the source file. data/reports/ is probed by extension by the
    download endpoint, so writing {id}.pdf next to {id}.docx / {id}.xlsx
    would make downloads serve the PDF conversion instead of the original
    deliverable. (The cache dir is wiped whenever the source changes, so
    the embedded PDF can never go stale either.)

    For spreadsheets, LibreOffice paginates according to the workbook's
    print setup (page size / orientation / fit-to-width / repeated title
    rows) — the excel_gen service writes reader-friendly defaults on
    every generated sheet, so the preview reads like a print preview.
    """
    if not is_available():
        preview_cache._log(
            "LibreOffice not available — cannot convert %s to PDF", source_path.suffix
        )
        return None

    async with _so_lock:
        rc, _, stderr = await _run_soffice(
            ["--convert-to", "pdf", "--outdir", str(cache_dir), str(source_path)]
        )

        if rc != 0:
            preview_cache._log(
                "soffice %s→PDF failed (rc=%d): %s",
                source_path.suffix,
                rc,
                stderr[:200],
            )
            return None

        pdf_path = cache_dir / f"{source_path.stem}.pdf"
        if not pdf_path.exists():
            preview_cache._log("%s→PDF output not found: %s", source_path.suffix, pdf_path)
            return None

        preview_cache._log(
            "%s→PDF converted into cache: %s (%d bytes)",
            source_path.suffix,
            pdf_path.name,
            pdf_path.stat().st_size,
        )
        return pdf_path


async def convert_legacy_document(
    source_path: Path,
    target_format: str,
    out_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Convert a legacy/odd office file to a modern format via soffice.

    Used by the RAG ingestion path: .doc → .docx, .xls → .xlsx,
    .ppt → .pptx so the standard Python extractors (python-docx /
    openpyxl / python-pptx) can read them. Returns the converted file's
    path (inside out_dir, which defaults to a temp dir), or None.
    """
    if not is_available():
        return None
    if target_format not in ("docx", "xlsx", "pptx", "pdf"):
        return None

    out_dir = out_dir or Path(tempfile.mkdtemp(prefix="lo_convert_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    async with _so_lock:
        rc, _, stderr = await _run_soffice(
            ["--convert-to", target_format, "--outdir", str(out_dir), str(source_path)]
        )
        if rc != 0:
            preview_cache._log(
                "soffice %s→%s failed (rc=%d): %s",
                source_path.suffix,
                target_format,
                rc,
                stderr[:200],
            )
            return None
        converted = out_dir / f"{source_path.stem}.{target_format}"
        if not converted.exists():
            # soffice sometimes names outputs differently on exotic inputs
            candidates = sorted(out_dir.glob(f"*.{target_format}"))
            if not candidates:
                preview_cache._log(
                    "%s→%s output not found in %s",
                    source_path.suffix,
                    target_format,
                    out_dir,
                )
                return None
            converted = candidates[0]
        return converted

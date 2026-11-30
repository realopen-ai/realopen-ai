"""On-demand exports from saved WAVs; originals are never modified."""

import asyncio
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from contextlib import suppress
from pathlib import Path

from app.services import studio_audio

FORMATS = {
    "wav": ("audio/wav", None, []),
    "mp3": ("audio/mpeg", "libmp3lame", ["-b:a", "192k"]),
    "flac": ("audio/flac", "flac", ["-compression_level", "5"]),
}
_slots = asyncio.Semaphore(2)
MAX_OUTPUT_BYTES = 128 * 1024 * 1024


@lru_cache(maxsize=4)
def _encoders(executable, modified):
    try:
        encoders = subprocess.run(
            [executable, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        muxers = subprocess.run(
            [executable, "-hide_banner", "-muxers"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        audio = {
            parts[1]
            for line in encoders.stdout.splitlines()
            if len(parts := line.split()) >= 2 and re.fullmatch(r"A[.A-Z]{5}", parts[0])
        }
        outputs = {
            name
            for line in muxers.stdout.splitlines()
            if len(parts := line.split()) >= 2
            and re.fullmatch(r"[D.E]{1,2}", parts[0])
            and "E" in parts[0]
            for name in parts[1].split(",")
        }
        return {
            name
            for name, (_, encoder, _) in FORMATS.items()
            if encoder in audio and name in outputs
        }
    except (OSError, subprocess.SubprocessError):
        return set()


def capabilities():
    executable = shutil.which("ffmpeg")
    encoders = set()
    if executable:
        try:
            encoders = _encoders(executable, Path(executable).stat().st_mtime_ns)
        except OSError:
            pass
    return {
        "ffmpeg_available": bool(executable and encoders),
        "formats": [
            {"id": name, "available": encoder is None or name in encoders}
            for name, (_, encoder, _) in FORMATS.items()
        ],
    }


def filename(text, ident, format):
    # ASCII attachment names avoid header injection and platform-specific paths.
    title = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].rstrip("-")
    return f"{title or 'speech'}-{str(ident)[:8]}.{format}"


async def export(ident, format):
    if format not in FORMATS:
        raise ValueError("Unsupported audio export format.")
    record = await asyncio.to_thread(studio_audio.detail, ident)
    if format == "wav":
        return await asyncio.to_thread(studio_audio.read, ident), filename(
            record["text"], ident, format
        )
    available = await asyncio.to_thread(capabilities)
    if not any(item["id"] == format and item["available"] for item in available["formats"]):
        raise RuntimeError(
            "This export format is unavailable. Run runtime setup to install FFmpeg, then refresh."
        )
    async with _slots:
        executable = shutil.which("ffmpeg")
        if not executable:
            raise RuntimeError("FFmpeg is unavailable. Run runtime setup, then refresh.")
        source = studio_audio.folder(ident) / "audio.wav"
        # Validate again after waiting for a slot (the clip may have been deleted).
        await asyncio.to_thread(studio_audio.detail, ident)
        with tempfile.TemporaryDirectory(prefix="realopen-audio-export-") as directory:
            output = Path(directory) / "exported-audio"
            process = await asyncio.create_subprocess_exec(
                executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(source),
                "-map",
                "0:a:0",
                "-vn",
                "-map_metadata",
                "-1",
                "-c:a",
                FORMATS[format][1],
                *FORMATS[format][2],
                "-fs",
                str(MAX_OUTPUT_BYTES),
                "-f",
                format,
                str(output),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(process.wait(), timeout=120)
                if (
                    process.returncode
                    or not output.is_file()
                    or not 0 < output.stat().st_size < MAX_OUTPUT_BYTES
                ):
                    raise RuntimeError("Audio export failed. Please try again.")
                data = await asyncio.to_thread(output.read_bytes)
            finally:
                if process.returncode is None:
                    with suppress(ProcessLookupError):
                        process.kill()
                    await process.wait()
    return data, filename(record["text"], ident, format)

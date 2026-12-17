"""Shared FFmpeg discovery and cancellable execution for exports and conversions."""

import asyncio
import re
import shutil
import subprocess
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

slots = asyncio.Semaphore(2)


@lru_cache(maxsize=8)
def _inventory(executable, modified):
    values = []
    for kind in ("encoders", "muxers"):
        result = subprocess.run(
            [executable, "-hide_banner", "-" + kind],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        names = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            if kind == "encoders" and re.fullmatch(r"[VAS][.A-Z]{5}", parts[0]):
                names.add(parts[1])
            if kind == "muxers" and re.fullmatch(r"[D.E]{1,2}", parts[0]) and "E" in parts[0]:
                names.update(parts[1].split(","))
        values.append(names)
    return values[0], values[1]


def inventory():
    executable = shutil.which("ffmpeg")
    if not executable:
        return set(), set()
    try:
        return _inventory(executable, Path(executable).stat().st_mtime_ns)
    except (OSError, subprocess.SubprocessError):
        return set(), set()


async def run(arguments, progress=None, timeout=300, *, executable=None, cwd=None):
    executable = executable or shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg is unavailable.")
    return await run_process(
        executable,
        [
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            *(["-progress", "pipe:1", "-nostats"] if progress else []),
            *arguments,
        ],
        progress=progress,
        timeout=timeout,
        **({"cwd": cwd} if cwd is not None else {}),
    )


async def run_process(
    executable,
    arguments,
    progress=None,
    timeout=300,
    cwd=None,
    *,
    stderr=asyncio.subprocess.DEVNULL,
):
    process = await asyncio.create_subprocess_exec(
        executable,
        *arguments,
        stdout=asyncio.subprocess.PIPE if progress else asyncio.subprocess.DEVNULL,
        stderr=stderr,
        **({"cwd": cwd} if cwd is not None else {}),
    )
    try:

        async def finish():
            if progress:
                async for line in process.stdout:
                    key, _, value = line.decode(errors="replace").strip().partition("=")
                    if key == "out_time_us":
                        with suppress(ValueError):
                            progress(max(0, int(value)) / 1_000_000)
            await process.wait()

        await asyncio.wait_for(finish(), timeout)
        if process.returncode:
            raise RuntimeError("Media conversion failed.")
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()

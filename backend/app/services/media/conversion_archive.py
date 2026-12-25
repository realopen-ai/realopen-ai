"""Bounded ZIP downloads containing only completed converter results."""

import asyncio
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from app.services.media import converter as media_converter

MAX_ARCHIVE_BYTES = 512 * 1024**2
_slots = asyncio.Semaphore(1)


class ArchiveTooLarge(ValueError):
    pass


def build(ids):
    entries = []
    total = 0
    used = set()
    for ident in ids:
        path, name, _ = media_converter.download(ident)
        if not re.fullmatch(r"[^\W_][\w-]*\.[a-z0-9]+", name):
            raise ValueError("Invalid archive filename")
        total += path.stat().st_size
        if total > MAX_ARCHIVE_BYTES:
            raise ArchiveTooLarge("The selected results exceed 512 MiB.")
        stem, suffix = Path(name).stem, Path(name).suffix
        candidate, serial = name, 1
        while candidate in used:
            serial += 1
            candidate = f"{stem}-{serial}{suffix}"
        used.add(candidate)
        entries.append((path, candidate))
    directory = Path(tempfile.mkdtemp(prefix="realopen-converter-archive-"))
    target = directory / "converted-media.zip"
    try:
        with zipfile.ZipFile(
            target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
        ) as archive:
            copied = 0
            for path, name in entries:
                # Bound the bytes actually read, including if a result changes during archiving.
                with path.open("rb") as source, archive.open(name, "w", force_zip64=True) as output:
                    while data := source.read(1024**2):
                        copied += len(data)
                        if copied > MAX_ARCHIVE_BYTES:
                            raise ArchiveTooLarge("The selected results exceed 512 MiB.")
                        output.write(data)
        return target
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


async def create(ids):
    async with _slots:
        task = asyncio.create_task(asyncio.to_thread(build, ids))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # The file-writing thread must finish before its temporary directory is removed.
            try:
                path = await task
            except Exception:
                pass
            else:
                await asyncio.to_thread(shutil.rmtree, path.parent, True)
            raise

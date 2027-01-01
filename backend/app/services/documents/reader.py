"""Reads documents in a program of its own, which ends soon after.

Reading a PDF takes hundreds of megabytes, and the libraries for it keep a large
part of that until their program ends. The AI model needs it right after, when the
user asks about the document. DOCUMENT_READER_PROCESS=false reads in the backend.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import pickle
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import settings
from app.services.documents.file_check import PLAIN_TEXT

# A document is often followed by another one, or by the pictures in it.
IDLE_SECONDS = 20
_KEPT = 2
_DOCUMENTS_AT_ONCE = asyncio.Semaphore(3)

Source = bytes | Path


class ReaderStopped(RuntimeError):
    """The program ended before it gave its result."""


class _Helper:
    def __init__(self):
        context = multiprocessing.get_context("spawn")
        self.pipe, theirs = context.Pipe()
        self.process = context.Process(target=_serve, args=(theirs,), daemon=True)
        self.process.start()
        theirs.close()  # so that reading ends when the program does
        self.reading: Optional[Path] = None

    def ask(self, job: tuple, on_event: Callable[[str, Any], None]) -> Any:
        """Give a job and wait for its result. Called in a thread."""
        try:
            self.pipe.send(job)
            while True:
                kind, value = self.pipe.recv()
                if kind == "result":
                    return value
                if kind == "error":
                    raise value
                on_event(kind, value)
        except (EOFError, BrokenPipeError, ConnectionError) as error:
            raise ReaderStopped("Reading the document stopped unexpectedly.") from error

    def stop(self) -> None:
        if self.process.is_alive():
            self.process.kill()
        self.process.join(5)
        self.pipe.close()


_idle: list[tuple[_Helper, asyncio.TimerHandle]] = []
_working: set[_Helper] = set()
_inside = False  # True in the program itself


def enabled() -> bool:
    return settings.DOCUMENT_READER_PROCESS and not _inside


async def _run(
    job: tuple, on_event=lambda kind, value: None, reading: Optional[Path] = None
) -> Any:
    helper = None
    while _idle and helper is None:
        helper, timer = _idle.pop()
        timer.cancel()
        if not helper.process.is_alive():
            await asyncio.to_thread(helper.stop)
            helper = None
    if helper is None:
        helper = await asyncio.to_thread(_Helper)
    helper.reading = reading
    _working.add(helper)
    loop = asyncio.get_running_loop()
    kept = False
    try:
        result = await asyncio.to_thread(
            helper.ask,
            job,
            lambda kind, value: loop.call_soon_threadsafe(on_event, kind, value),
        )
        kept = True
        return result
    except ReaderStopped:
        raise
    except Exception:
        kept = True  # the document could not be read, the program is fine
        raise
    finally:
        _working.discard(helper)
        if kept and len(_idle) < _KEPT:
            _idle.append((helper, loop.call_later(IDLE_SECONDS, _retire, helper)))
        else:  # also when the reading was cancelled
            helper.process.kill()
            loop.run_in_executor(None, helper.stop)


def _retire(helper: _Helper) -> None:
    _idle[:] = [entry for entry in _idle if entry[0] is not helper]
    asyncio.get_running_loop().run_in_executor(None, helper.stop)


def stop_reading(folder: Path) -> None:
    """End the reading of the files in a folder that is about to be deleted."""
    for helper in list(_working):
        if helper.reading is not None and folder in helper.reading.parents:
            helper.process.kill()
            helper.process.join(5)


async def extract(
    source: Source,
    filename: str,
    language=None,
    progress: Optional[Callable[[str], None]] = None,
    on_pages: Optional[Callable[[int, int], None]] = None,
    **options,
):
    """The same as extraction.extract, in a program of its own.

    *on_pages* receives the pages read and their total.
    """
    if not enabled() or filename.lower().rpartition(".")[2] in PLAIN_TEXT:
        return await _extract_here(source, filename, language, progress, on_pages, options)

    def event(kind: str, value: Any) -> None:
        if kind == "scanned" and progress:
            progress(value)
        elif kind == "pages" and on_pages:
            on_pages(*value)

    async with _DOCUMENTS_AT_ONCE:
        return await _run(
            ("extract", source, filename, language, options),
            event,
            reading=source if isinstance(source, Path) else None,
        )


async def _extract_here(source, filename, language, progress, on_pages, options):
    from app.services.documents import extraction
    from app.services.documents.pdf_text import watch_pages

    with watch_pages(on_pages):
        return await extraction.extract(
            source, filename, language=language, progress=progress, **options
        )


async def recognize(image: bytes, language: str):
    """The text in a picture, without loading the recognition into the backend."""
    return await _run(("recognize", image, language))


# ── In the program itself ───────────────────────────────────────────────────


def _serve(pipe) -> None:
    global _inside
    _inside = True
    threading.Thread(target=_end_with_the_backend, daemon=True).start()
    sending = threading.Lock()

    def send(kind: str, value: Any) -> None:
        with sending:
            pipe.send((kind, value))

    while True:
        try:
            job = pipe.recv()
        except (EOFError, OSError):
            return
        try:
            result = asyncio.run(_do(job, send))
        except Exception as error:
            send("error", _sendable(error))
        else:
            send("result", result)
            del result
        del job


async def _do(job: tuple, send: Callable[[str, Any], None]) -> Any:
    if job[0] == "recognize":
        from app.services.documents import ocr

        return await ocr.recognize(*job[1:])
    _, source, filename, language, options = job
    return await _extract_here(
        source,
        filename,
        language,
        lambda count: send("scanned", count),
        lambda count, total: send("pages", (count, total)),
        options,
    )


def _sendable(error: Exception) -> Exception:
    try:
        pickle.loads(pickle.dumps(error))
        return error
    except Exception:
        kind = ValueError if isinstance(error, ValueError) else RuntimeError
        return kind(f"{type(error).__name__}: {error}")


def _end_with_the_backend() -> None:
    """A long scan must not go on after the app was closed or ended by force."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)

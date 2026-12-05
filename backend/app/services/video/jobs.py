"""Durable video jobs with cancellation and explicit restart recovery."""

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import json
import logging
from uuid import UUID, uuid4

from filelock import FileLock, Timeout
from app.config import settings
from app.services.video import studio as studio_video, sequence as video_sequence

logger = logging.getLogger(__name__)
PENDING = {"waiting", "running", "cancelling"}
_tasks = {}


def root():
    return settings.get_data_dir() / "studio-video-jobs"


def folder(ident):
    base = root().resolve()
    path = base / str(UUID(str(ident)))
    if path.is_symlink() or path.resolve().parent != base:
        raise ValueError("Invalid video job")
    return path


def read(ident):
    path = folder(ident) / "job.json"
    if path.is_symlink():
        raise ValueError("Invalid video job")
    record = json.loads(path.read_text())
    if (
        not isinstance(record, dict)
        or record.get("id") != str(UUID(str(ident)))
        or record.get("state") not in PENDING | {"completed", "failed", "cancelled"}
        or record.get("operation") not in {"generate", "edit", "continue"}
        or not isinstance(record.get("parameters"), dict)
        or not isinstance(record.get("message"), str)
        or not isinstance(record.get("created_at"), str)
    ):
        raise ValueError("Invalid video job")
    datetime.fromisoformat(record["created_at"])
    if record.get("state") in PENDING and (folder(ident) / "cancel").exists():
        record["state"] = "cancelling"
    return record


def write(record):
    directory = folder(record["id"])
    part = directory / "job.json.part"
    part.write_text(json.dumps(record))
    part.replace(directory / "job.json")


def history():
    records = []
    if root().is_dir():
        for path in root().iterdir():
            try:
                record = read(path.name)
                if record["state"] in PENDING:
                    lock = FileLock(path / ".active", timeout=0)
                    try:
                        lock.acquire()
                    except Timeout:
                        pass
                    else:
                        try:
                            record.update(
                                state="failed",
                                message="The runtime restarted before this job finished. Retry the job.",
                            )
                            write(record)
                            video_sequence.cleanup(path)
                            record["can_resume"] = video_sequence.resumable(record, path)
                            write(record)
                        finally:
                            lock.release()
                records.append(record)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return sorted(records, key=lambda row: row["created_at"], reverse=True)[:50]


def create(operation, parameters, image=None):
    if sum(row["state"] in PENDING for row in history()) >= 8:
        raise ValueError("The video queue is full. Wait for a job to finish.")
    ident = str(uuid4())
    directory = folder(ident)
    directory.mkdir(parents=True)
    record = {
        "id": ident,
        "operation": operation,
        "parameters": parameters,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": "waiting",
        "message": "Waiting for the runtime",
        "result": None,
    }
    if image:
        (directory / "source.png").write_bytes(image)
    lock = FileLock(directory / ".active", timeout=0)
    lock.acquire()
    try:
        write(record)
        task = asyncio.create_task(run(record, lock))
    except BaseException:
        lock.release()
        raise
    _tasks[ident] = task
    task.add_done_callback(
        lambda finished: _tasks.pop(ident, None) if _tasks.get(ident) is finished else None
    )
    return record


async def cancel(ident):
    record = read(ident)
    if record["state"] not in PENDING:
        return record
    (folder(ident) / "cancel").touch()
    task = _tasks.get(str(ident))
    if task:
        with suppress(asyncio.CancelledError):
            await task
    return read(ident)


async def retry(ident):
    ident = str(ident)
    lock = FileLock(folder(ident) / ".active", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        raise ValueError("This video job is already active.") from None
    try:
        record = read(ident)
        if record["state"] not in {"failed", "cancelled"} or not video_sequence.resumable(
            record, folder(ident)
        ):
            raise ValueError("This video job cannot be resumed.")
        if sum(row["state"] in PENDING for row in history()) >= 8:
            raise ValueError("The video queue is full.")
        (folder(ident) / "cancel").unlink(missing_ok=True)
        record.update(
            state="waiting", message="Resuming video", result=None, can_resume=False, percent=0
        )
        record["attempts"] = record.get("attempts", 1) + 1
        write(record)
        task = asyncio.create_task(run(record, lock))
        _tasks[ident] = task
        task.add_done_callback(
            lambda finished: _tasks.pop(ident, None) if _tasks.get(ident) is finished else None
        )
        return record
    except BaseException:
        lock.release()
        raise


async def wait(ident, on_progress=None):
    """Wait across API workers; cancelling a chat also cancels its owned job."""
    previous = None
    try:
        while True:
            record = await asyncio.to_thread(read, ident)
            progress = {
                key: record.get(key)
                for key in (
                    "state",
                    "message",
                    "stage",
                    "step",
                    "steps",
                    "percent",
                    "segment",
                    "segments",
                )
            }
            if progress != previous and on_progress:
                on_progress(progress)
            previous = progress
            if record["state"] == "completed":
                return record["result"]
            if record["state"] not in PENDING:
                raise RuntimeError(record["message"])
            await asyncio.sleep(0.25)
    except asyncio.CancelledError:
        await asyncio.shield(cancel(ident))
        raise


async def run(record, lock):
    ident = record["id"]
    directory = folder(ident)
    operation = None
    watcher = None
    try:
        record.update(state="running")
        write(record)

        def progress(event):
            if "percent" in event:
                event = {**event, "percent": max(record.get("percent") or 0, event["percent"])}
            record.update(
                {
                    key: event[key]
                    for key in (
                        "message",
                        "stage",
                        "step",
                        "steps",
                        "percent",
                        "segment",
                        "segments",
                    )
                    if key in event
                }
            )
            write(record)

        async def work():
            parameters = record["parameters"]
            if record["operation"] == "edit":
                return await studio_video.edit(
                    parameters["source_id"],
                    studio_video.EditOptions.model_validate(parameters["options"]),
                    lambda percent: progress(
                        {"percent": percent, "message": "Exporting edited video"}
                    ),
                )
            return await video_sequence.render(record, directory, progress)

        async def watch():
            while True:
                if (directory / "cancel").exists():
                    operation.cancel()
                    return
                await asyncio.sleep(0.2)

        operation = asyncio.create_task(work())
        watcher = asyncio.create_task(watch())
        result = await operation
        record.update(state="completed", message="Video ready", result=result, percent=100)
    except asyncio.CancelledError:
        record.update(state="cancelled", message="Cancelled")
    except Exception as exc:
        logger.exception("Studio video job failed")
        # Runtime validation errors are authored locally; transport errors may contain URLs.
        message = (
            str(exc)
            if type(exc) in {RuntimeError, ValueError}
            else "Video processing failed. Check the runtime log and retry."
        )
        record.update(state="failed", message=message)
    finally:
        if operation and not operation.done():
            operation.cancel()
            with suppress(asyncio.CancelledError):
                await operation
        if watcher:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
        completed = record["state"] == "completed"
        video_sequence.cleanup(directory, completed=completed)
        record["can_resume"] = not completed and video_sequence.resumable(record, directory)
        write(record)
        lock.release()


async def shutdown():
    tasks = list(_tasks.items())
    for ident, _ in tasks:
        (folder(ident) / "cancel").touch()
    if tasks:
        await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)

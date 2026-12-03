"""Durable video jobs with cancellation and explicit restart recovery."""

import asyncio
import base64
from contextlib import aclosing, suppress
from datetime import datetime, timezone
import json
import logging
import secrets
from uuid import UUID, uuid4

from filelock import FileLock, Timeout
from app.config import settings
from app.services import studio_video, video_runtime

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
        or record.get("operation") not in {"generate", "edit"}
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
                            (path / "source.png").unlink(missing_ok=True)
                            (path / "result.mp4").unlink(missing_ok=True)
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
    task.add_done_callback(lambda _: _tasks.pop(ident, None))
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


async def wait(ident, on_progress=None):
    """Wait across API workers; cancelling a chat also cancels its owned job."""
    previous = None
    try:
        while True:
            record = await asyncio.to_thread(read, ident)
            progress = {
                key: record.get(key)
                for key in ("state", "message", "stage", "step", "steps", "percent")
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
            record.update(
                {
                    key: event[key]
                    for key in ("message", "stage", "step", "steps", "percent")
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
            image = (directory / "source.png").read_bytes()
            seed = parameters.get("seed")
            if seed is None:
                seed = secrets.randbelow(2**32)
            record["parameters"]["seed"] = seed
            result = None
            async with aclosing(
                video_runtime.events(
                    "generate",
                    model=(parameters.get("model") or video_runtime.MODEL),
                    prompt=parameters["prompt"],
                    seconds=parameters["seconds"],
                    seed=seed,
                    image=base64.b64encode(image).decode(),
                )
            ) as stream:
                async for event in stream:
                    if event.get("event") == "error":
                        raise RuntimeError(event.get("message", "Video generation failed."))
                    if event.get("event") == "done":
                        data = base64.b64decode(event["video"], validate=True)
                        if len(data) > 16 * 1024**2:
                            raise ValueError("Video result exceeds the supported size")
                        target = directory / "result.mp4"
                        target.write_bytes(data)
                        info = await studio_video.media_converter.probe(target)
                        expected_frames = 25 if parameters["seconds"] == 1 else 49
                        if (info["width"], info["height"]) != (1152, 720) or abs(
                            info["duration"] - expected_frames / 24
                        ) > 0.1:
                            raise ValueError("The video runtime returned an invalid clip.")
                        result = await studio_video.publish(
                            target,
                            name=parameters["prompt"],
                            origin="generated",
                            recipe={
                                **parameters,
                                "model": (parameters.get("model") or video_runtime.MODEL),
                                "steps": video_runtime.MODELS[
                                    (parameters.get("model") or video_runtime.MODEL)
                                ]["steps"],
                                "bits": 8,
                                "upscaler": "lanczos",
                                "output": "720p",
                            },
                            source_image=image,
                        )
                        target.unlink(missing_ok=True)
                    else:
                        progress(event)
            if not result:
                raise RuntimeError("The video worker returned no video.")
            return result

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
        write(record)
        (directory / "source.png").unlink(missing_ok=True)
        (directory / "result.mp4").unlink(missing_ok=True)
        lock.release()


async def shutdown():
    tasks = list(_tasks.items())
    for ident, _ in tasks:
        (folder(ident) / "cancel").touch()
    if tasks:
        await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)

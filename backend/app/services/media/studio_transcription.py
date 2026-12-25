"""Durable, bounded file transcription through the configured voice ASR."""

import asyncio
import base64
from contextlib import suppress
from datetime import datetime, timezone
import json
import logging
import shutil
from types import SimpleNamespace
from uuid import UUID, uuid4

from filelock import FileLock, Timeout
import httpx
from app.config import settings
from app.services.media import (
    alignment,
    converter as media_converter,
    ffmpeg as media_ffmpeg,
    studio_audio,
    subtitles as subtitle_service,
)
from app.services.video import studio as studio_video
from app.services.images import diffusion
from app.voice.asr import AsrError, create_asr_engine
from app.voice.asr.languages import spoken_language

logger = logging.getLogger(__name__)
PENDING = {"waiting", "running", "cancelling"}
CHUNK_BYTES = 30 * 16000 * 2
MAX_TEXT = 1_000_000
# Waits before a piece is tried again: a speech service that restarts or is busy
# for a moment must not cost half an hour of finished work.
RETRY_DELAYS = (2, 10, 30)
_tasks = {}


def root():
    return settings.get_data_dir() / "studio-transcripts"


def folder(ident):
    base = root().resolve()
    path = base / str(UUID(str(ident)))
    if path.is_symlink() or path.resolve().parent != base:
        raise ValueError("Invalid transcript")
    return path


def read(ident):
    path = folder(ident) / "record.json"
    if path.is_symlink():
        raise ValueError("Invalid transcript")
    value = json.loads(path.read_text())
    if (
        not isinstance(value, dict)
        or value.get("id") != str(UUID(str(ident)))
        or value.get("state") not in PENDING | {"completed", "failed", "cancelled"}
        or not isinstance(value.get("text"), str)
        or len(value["text"]) > MAX_TEXT
    ):
        raise ValueError("Invalid transcript")
    if value["state"] in PENDING and (folder(ident) / "cancel").exists():
        value.update(state="cancelling", message="Cancelling active transcription work")
    return value


def write(record):
    part = folder(record["id"]) / "record.part.json"
    part.write_text(json.dumps(record, ensure_ascii=False))
    part.replace(folder(record["id"]) / "record.json")


def clean(directory, *, keep=None):
    for name in ("source", "audio.pcm", "preview.wav"):
        if name != keep:
            (directory / name).unlink(missing_ok=True)


def history():
    result = []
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
                                message="Transcription was interrupted. Submit the source again.",
                            )
                            clean(path)
                            write(record)
                        finally:
                            lock.release()
                result.append(
                    {
                        key: value
                        for key, value in record.items()
                        if key not in {"text", "chunks", "spec", "cues", "source_media_type"}
                    }
                )
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return sorted(result, key=lambda row: row["created_at"], reverse=True)[:50]


async def completed_io(function, *args):
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def create(
    *,
    upload=None,
    audio_id=None,
    video_id=None,
    subtitles=False,
    timing_method="estimated",
    alignment_language=None,
    language=None,
):
    if sum(value is not None for value in (upload, audio_id, video_id)) != 1:
        raise ValueError("Choose exactly one source")
    if not settings.VOICE_ENABLED:
        raise ValueError("Enable Voice and install its speech recognition model in Settings.")
    if sum(row["state"] in PENDING for row in history()) >= 8:
        raise ValueError("The transcription queue is full.")
    if timing_method not in {"estimated", "aligned"}:
        raise ValueError("Choose a subtitle timing method")
    if timing_method == "aligned":
        if not subtitles or alignment_language not in alignment.LANGUAGES:
            raise ValueError("Choose a supported spoken language for word alignment")
        readiness = await alignment.status()
        if not readiness["eligible"] or not readiness["installed"]:
            raise ValueError("Install the subtitle alignment model first")
    spec = settings.get_voice_config().asr
    if not spec or not spec.model:
        raise ValueError("Configure a speech recognition model first.")
    values = {
        key: getattr(spec, key, None)
        for key in ("provider", "model", "revision", "runtime", "language")
    }
    values["language"] = (
        alignment_language
        if timing_method == "aligned"
        else spoken_language(language, values["language"])
    )
    upload_info = None
    directory = None
    try:
        if upload is not None:
            upload_info = await media_converter.upload(upload)
            source = media_converter.folder(upload_info["id"]) / "source"
            name = upload_info["name"]
        elif audio_id is not None:
            clip = await asyncio.to_thread(studio_audio.detail, audio_id)
            source = studio_audio.folder(audio_id) / "audio.wav"
            name = clip["text"][:100] or "Speech clip"
        else:
            clip = await asyncio.to_thread(studio_video.detail, video_id)
            source = studio_video.file(video_id)
            name = clip["name"]
        info = await media_converter.probe(source, **({"oriented": True} if subtitles else {}))
        if not info["audio"] or not 0 < info["duration"] <= 1800:
            raise ValueError("Choose audio or video with an audio track, up to 30 minutes.")
        ident = str(uuid4())
        directory = folder(ident)
        directory.mkdir(parents=True)
        await completed_io(shutil.copyfile, source, directory / "source")
        record = {
            "id": ident,
            "name": name,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "state": "waiting",
            "message": "Waiting for speech recognition",
            "percent": 0,
            "duration": info["duration"],
            "text": "",
            "chunks": [],
            "edited": False,
            "model": values["model"],
            "spec": values,
            "subtitles": subtitles,
            "cues": [],
            "subtitle_timing": "estimated" if subtitles else None,
            "timing_method": timing_method,
            "alignment": {
                "model": readiness.get("model", alignment.MODEL),
                "backend": readiness.get("backend", "mlx"),
                "language": alignment_language,
                "aligned_chunks": 0,
                "estimated_chunks": 0,
            }
            if timing_method == "aligned"
            else None,
            "preview": None,
            "source_media_type": info.get("media_type"),
        }
        if sum(row["state"] in PENDING for row in history()) >= 8:
            raise ValueError("The transcription queue is full.")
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
        return public(record)
    except BaseException:
        if directory:
            shutil.rmtree(directory, ignore_errors=True)
        raise
    finally:
        if upload_info:
            await asyncio.to_thread(shutil.rmtree, media_converter.folder(upload_info["id"]), True)


def public(record):
    value = {
        key: value for key, value in record.items() if key not in {"spec", "source_media_type"}
    }
    if record.get("preview") and record["state"] == "completed":
        value["preview_url"] = f"/api/studio/transcripts/{record['id']}/preview"
    return value


def joined(text, more, *, lines=False):
    """Add what was recognized next; a sentence that goes on stays on its line."""
    if not text or not more:
        return text or more
    ended = lines or text[-1] in ".!?…؟。！？"
    return text + ("\n" if ended else " ") + more


async def recognize_once(engine, audio):
    """Speech in one piece; a cancelled job waits for the running inference."""
    hardware = None
    if not settings.VOICE_RUNTIME_URL:
        hardware = await diffusion._lock()
    try:

        async def infer():
            await engine.start_stream()
            await engine.feed_audio(audio)
            return await engine.finish_stream()

        inference = asyncio.create_task(infer())
        try:
            return await asyncio.shield(inference)
        except asyncio.CancelledError:
            with suppress(AsrError):
                await inference
            raise
    finally:
        try:
            await engine.cancel()
        finally:
            if hardware:
                hardware.release()


async def recognize(engine, audio):
    for delay in RETRY_DELAYS:
        try:
            return await recognize_once(engine, audio)
        except AsrError as error:
            logger.warning("Speech recognition failed, trying again in %ss: %s", delay, error)
        await asyncio.sleep(delay)
    return await recognize_once(engine, audio)


async def run(record, lock):
    directory = folder(record["id"])
    operation = watcher = None
    try:

        async def work():
            record.update(state="running", message="Extracting audio", percent=1)
            write(record)
            pcm = directory / "audio.pcm"
            async with media_ffmpeg.slots:
                await media_ffmpeg.run(
                    [
                        "-protocol_whitelist",
                        "file,pipe",
                        "-format_whitelist",
                        media_converter.DEMUXERS,
                        "-i",
                        str(directory / "source"),
                        "-map",
                        "0:a:0",
                        "-vn",
                        *(
                            ["-af", "aresample=async=1:first_pts=0"]
                            if record.get("subtitles")
                            else []
                        ),
                        "-t",
                        "1800",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-f",
                        "s16le",
                        str(pcm),
                    ],
                    timeout=180,
                )
            size = pcm.stat().st_size
            if not size or size > 1800 * 32000 or size % 2:
                raise ValueError("Invalid decoded audio")
            engine = create_asr_engine(SimpleNamespace(**record["spec"], inference_timeout=300))
            try:
                with pcm.open("rb") as stream:
                    offset = 0
                    while data := stream.read(CHUNK_BYTES):
                        if offset + len(data) < size:
                            data = data[
                                : await asyncio.to_thread(subtitle_service.pause_cut, data)
                            ]
                            stream.seek(offset + len(data))
                        record.update(
                            message="Transcribing audio",
                            percent=5
                            + int(offset / size * (65 if record.get("alignment") else 90)),
                        )
                        write(record)
                        regions = (
                            await asyncio.to_thread(subtitle_service.speech_regions, data)
                            if record.get("subtitles")
                            else [(0, len(data))]
                        )
                        for begin, finish in regions:
                            text = await recognize(engine, data[begin:finish])
                            if not isinstance(text, str):
                                raise ValueError("Invalid ASR response")
                            chunk = {
                                "start": round((offset + begin) / 32000, 3),
                                "end": round(min(record["duration"], (offset + finish) / 32000), 3),
                                "text": text.strip(),
                            }
                            combined = joined(
                                record["text"], chunk["text"], lines=record.get("subtitles")
                            )
                            if len(combined) > MAX_TEXT:
                                raise ValueError("Transcript exceeds its size limit")
                            record["chunks"].append(chunk)
                            record["text"] = combined
                            if record.get("subtitles"):
                                record["cues"].extend(
                                    subtitle_service.estimate_cues(
                                        chunk["text"], chunk["start"], chunk["end"]
                                    )
                                )
                                if len(record["cues"]) > subtitle_service.MAX_CUES:
                                    raise ValueError("Too many subtitle cues")
                            write(record)
                        offset += len(data)
                        write(record)
            finally:
                await engine.cancel()
            if record.get("alignment"):
                await align_subtitles(record, pcm)
            if record.get("subtitles"):
                record["cues"] = subtitle_service.validate_cues(record["cues"], record["duration"])
                media_type = record.get("source_media_type")
                if media_type in {"video/mp4", "video/webm", "video/quicktime"}:
                    record["preview"] = {"kind": "video", "media_type": media_type}
                else:
                    await completed_io(
                        subtitle_service.audio_preview, pcm, directory / "preview.wav"
                    )
                    record["preview"] = {"kind": "audio", "media_type": "audio/wav"}
            record.update(state="completed", message="Transcript ready", percent=100)
            write(record)

        async def watch():
            while True:
                if (directory / "cancel").exists():
                    operation.cancel()
                    return
                await asyncio.sleep(0.2)

        operation = asyncio.create_task(work())
        watcher = asyncio.create_task(watch())
        await operation
    except asyncio.CancelledError:
        record.update(state="cancelled", message="Cancelled")
    except Exception:
        logger.exception("Studio transcription failed")
        record.update(
            state="failed",
            message="Transcription failed. Check the speech recognition model and runtime, then retry.",
        )
    finally:
        if operation and not operation.done():
            operation.cancel()
            with suppress(asyncio.CancelledError):
                await operation
        if watcher:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
        keep = None
        if record["state"] == "completed" and record.get("preview"):
            keep = "source" if record["preview"]["kind"] == "video" else "preview.wav"
        clean(directory, keep=keep)
        write(record)
        lock.release()


async def align_subtitles(record, pcm):
    """Recognize first, then align bounded batches without holding the ASR lock."""
    chunks = [chunk for chunk in record["chunks"] if chunk["text"]]
    record["cues"] = []
    metadata = record["alignment"]
    processed = 0

    async def apply(batch):
        nonlocal processed
        record.update(
            message="Aligning subtitle words",
            percent=70 + int(processed / max(1, len(chunks)) * 25),
        )
        write(record)
        try:
            words = await alignment.align([payload for _, payload in batch], metadata["language"])
        except (OSError, RuntimeError, ValueError, httpx.HTTPError):
            logger.exception("Subtitle alignment batch failed; retaining estimated timings")
            words = [None] * len(batch)
        for (chunk, _), spans in zip(batch, words):
            try:
                cues = subtitle_service.aligned_cues(
                    spans, chunk["text"], chunk["start"], chunk["end"]
                )
            except (ValueError, TypeError, AttributeError, KeyError):
                cues = subtitle_service.estimate_cues(chunk["text"], chunk["start"], chunk["end"])
                metadata["estimated_chunks"] += 1
            else:
                metadata["aligned_chunks"] += 1
            record["cues"].extend(cues)
            if len(record["cues"]) > subtitle_service.MAX_CUES:
                raise ValueError("Too many subtitle cues")
        processed += len(batch)
        write(record)

    with pcm.open("rb") as stream:
        batch, size = [], 0
        for chunk in chunks:
            begin = round(chunk["start"] * 16000) * 2
            finish = min(pcm.stat().st_size, round(chunk["end"] * 16000) * 2)
            stream.seek(begin)
            data = stream.read(finish - begin)
            if batch and (size + len(data) > CHUNK_BYTES or len(batch) >= 100):
                await apply(batch)
                batch, size = [], 0
            batch.append((chunk, {"audio": base64.b64encode(data).decode(), "text": chunk["text"]}))
            size += len(data)
        if batch:
            await apply(batch)
    record["subtitle_timing"] = (
        "mixed"
        if metadata["aligned_chunks"] and metadata["estimated_chunks"]
        else "aligned"
        if metadata["aligned_chunks"]
        else "estimated"
    )
    record["alignment_warning"] = bool(metadata["estimated_chunks"])


def cancel(ident):
    record = read(ident)
    if record["state"] in PENDING:
        (folder(ident) / "cancel").touch()
    return public(read(ident))


def update(ident, text=None, cues=None):
    lock = FileLock(folder(ident) / ".active", timeout=0)
    with lock:
        record = read(ident)
        if record["state"] != "completed":
            raise ValueError("Wait for transcription to finish")
        if cues is not None:
            record["cues"] = subtitle_service.validate_cues(cues, record["duration"])
            record["subtitle_timing"] = "edited"
            text = "\n".join(cue["text"].replace("\n", " ") for cue in record["cues"])
        elif record.get("cues") and text != record["text"]:
            raise ValueError("Edit subtitle cues to preserve their timing")
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise ValueError("Invalid transcript text")
        record.update(text=text, edited=True)
        write(record)
        return public(record)


def delete(ident):
    lock = FileLock(folder(ident) / ".active", timeout=0)
    with lock:
        read(ident)
        shutil.rmtree(folder(ident))


async def shutdown():
    tasks = list(_tasks.items())
    for ident, _ in tasks:
        (folder(ident) / "cancel").touch()
    if tasks:
        await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)

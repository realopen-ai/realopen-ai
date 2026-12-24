"""Durable Studio audio clips, published atomically with their metadata."""

import io
import json
import math
import tempfile
import wave
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from app.config import settings


def root():
    return settings.get_data_dir() / "studio-audio"


def folder(ident):
    target = root() / str(UUID(str(ident)))
    if target.is_symlink() or not target.resolve().is_relative_to(root().resolve()):
        raise ValueError("Invalid audio clip")
    return target


def save(text, voice, audio):
    duration = wav_duration(io.BytesIO(audio))
    with tempfile.TemporaryDirectory(prefix=".audio-", dir=ensure_root()) as staging:
        staged = Path(staging) / "clip"
        staged.mkdir()
        (staged / "audio.wav").write_bytes(audio)
        return publish(staged, text, voice, duration)


def ensure_root():
    root().mkdir(parents=True, exist_ok=True)
    return root()


def wav_duration(source):
    with wave.open(source, "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Empty audio clip")
    return duration


def publish(staged, text, voice, duration, *, normalized=None, original_duration=None):
    ident = uuid4()
    record = {
        "id": str(ident),
        "text": text,
        "voice": voice,
        "duration": duration,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "audio_url": f"/api/studio/audio/{ident}/audio",
    }
    if normalized is not None:
        record.update(
            original_url=f"/api/studio/audio-enhance/{ident}/original",
            normalized=normalized,
            original_duration=original_duration or duration,
        )
    (staged / "clip.json").write_text(json.dumps(record), encoding="utf-8")
    staged.replace(folder(ident))
    return record


def detail(ident):
    target = folder(ident)
    metadata, audio = target / "clip.json", target / "audio.wav"
    if metadata.is_symlink() or audio.is_symlink() or not audio.is_file():
        raise ValueError("Audio clip is unavailable")
    record = json.loads(metadata.read_text(encoding="utf-8"))
    if (
        not isinstance(record, dict)
        or record.get("id") != str(UUID(str(ident)))
        or record.get("audio_url") != f"/api/studio/audio/{ident}/audio"
        or not isinstance(record.get("text"), str)
        or not isinstance(record.get("voice"), str)
        or not isinstance(record.get("duration"), (int, float))
        or not math.isfinite(record["duration"])
        or record["duration"] <= 0
    ):
        raise ValueError("Invalid audio clip")
    datetime.fromisoformat(record["created_at"])
    return record


def history(offset=0):
    records = []
    if root().exists():
        for path in root().iterdir():
            try:
                records.append(detail(path.name))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    records.sort(key=lambda row: (row["created_at"], row["id"]), reverse=True)
    return {"items": records[offset : offset + 30], "more": len(records) > offset + 30}


def read(ident):
    detail(ident)
    return (folder(ident) / "audio.wav").read_bytes()


def delete(ident):
    target = folder(ident)
    (target / "clip.json").unlink()
    (target / "audio.wav").unlink(missing_ok=True)
    (target / "original.wav").unlink(missing_ok=True)
    target.rmdir()

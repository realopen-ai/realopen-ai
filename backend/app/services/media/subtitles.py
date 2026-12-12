"""Bounded speech segmentation and validated, plain-text subtitle formats.

Energy boundaries estimate speech regions; they are not forced word alignment.
"""

import html
import math
import textwrap
import wave
from uuid import uuid4

import numpy as np

MAX_CUES = 3000
MAX_TEXT = 1_000_000
RATE = 16000
FRAME_SAMPLES = 1600


def speech_regions(pcm: bytes):
    """Find speech-sized regions in at most one 30-second PCM window."""
    if len(pcm) > 30 * 32000 or len(pcm) % 2:
        raise ValueError("PCM region must be bounded to 30 seconds")
    samples = np.frombuffer(pcm, dtype="<i2")
    if not len(samples) or not np.any(samples):
        return []
    energy = [
        float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        for i in range(0, len(samples), FRAME_SAMPLES)
        if len(frame := samples[i : i + FRAME_SAMPLES])
    ]
    active = [value >= 180 for value in energy]
    if not any(active):
        # Quiet speech must not be discarded just because it misses the threshold.
        return [(0, len(pcm))]
    ranges = []
    start = last = None
    for index, voiced in enumerate(active):
        if voiced:
            if start is None:
                start = index
            last = index
        if start is not None and (
            index - last >= 4 or index - start >= 119 or index == len(active) - 1
        ):
            end = min(len(samples), (last + 1) * FRAME_SAMPLES + 1600)
            begin = max(0, start * FRAME_SAMPLES - 1600)
            if ranges:
                begin = max(begin, ranges[-1][1] // 2)
            if end > begin:
                ranges.append((begin * 2, end * 2))
            start = last = None
    return ranges


def estimate_cues(text, start, end):
    text = " ".join(text.split())
    if not text:
        return []
    lines = textwrap.wrap(text, width=42, break_long_words=True, break_on_hyphens=False)
    parts = ["\n".join(lines[index : index + 2]) for index in range(0, len(lines), 2)]
    total = sum(max(1, len(part.replace("\n", ""))) for part in parts)
    elapsed = 0
    cues = []
    for index, part in enumerate(parts):
        begin = start + (end - start) * elapsed / total
        elapsed += max(1, len(part.replace("\n", "")))
        finish = end if index == len(parts) - 1 else start + (end - start) * elapsed / total
        cues.append(
            {"id": str(uuid4()), "start": round(begin, 3), "end": round(finish, 3), "text": part}
        )
    return cues


def validate_cues(cues, duration):
    if not isinstance(cues, list) or len(cues) > MAX_CUES:
        raise ValueError("Invalid cue list")
    previous = 0
    identifiers = set()
    total = 0
    result = []
    for cue in cues:
        ident = cue.get("id")
        start, end, text = cue.get("start"), cue.get("end"), cue.get("text")
        if (
            not isinstance(ident, str)
            or not 1 <= len(ident) <= 64
            or ident in identifiers
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
            or not math.isfinite(start)
            or not math.isfinite(end)
            or start < previous
            or end <= start
            or end > duration + 0.001
            or not isinstance(text, str)
            or not text.strip()
        ):
            raise ValueError("Invalid subtitle cue")
        start, end = round(start, 3), round(min(end, math.floor(duration * 1000 + 1e-7) / 1000), 3)
        if end <= start or start < previous:
            raise ValueError("Subtitle cue is shorter than one millisecond")
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        total += len(text)
        if total > MAX_TEXT:
            raise ValueError("Subtitles exceed size limit")
        identifiers.add(ident)
        previous = end
        result.append({"id": ident, "start": start, "end": end, "text": text})
    return result


def timestamp(seconds, separator):
    value = round(seconds * 1000)
    hours, value = divmod(value, 3_600_000)
    minutes, value = divmod(value, 60_000)
    seconds, milliseconds = divmod(value, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{milliseconds:03d}"


def export(cues, duration, format):
    cues = validate_cues(cues, duration)
    if not cues or format not in {"srt", "vtt"}:
        raise ValueError("Subtitles are unavailable")
    separator = "," if format == "srt" else "."
    blocks = []
    for index, cue in enumerate(cues, 1):
        blocks.append(
            f"{index}\n{timestamp(cue['start'], separator)} --> {timestamp(cue['end'], separator)}\n{html.escape(cue['text'], quote=False)}\n"
        )
    return ("WEBVTT\n\n" if format == "vtt" else "") + "\n".join(blocks)


def audio_preview(source, destination):
    """Copy decoded audio into a browser-playable WAV with bounded buffers."""
    with source.open("rb") as pcm, wave.open(str(destination), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        while data := pcm.read(32000 * 10):
            output.writeframesraw(data)

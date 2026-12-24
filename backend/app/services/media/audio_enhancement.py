"""Local noise reduction, loudness normalization and shorter pauses for Studio audio."""

import json
import math
import shutil
import tempfile
import wave
from pathlib import Path

from app.services.media import converter, ffmpeg, studio_audio

NOISE_REDUCTION = {"off": 0, "light": 6, "medium": 12, "strong": 18}
# The longest pause that is left, in seconds.
PAUSES = {"natural": 0.7, "tight": 0.3}
# Quieter than the recording's own loudness by this much counts as a pause (dB).
PAUSE_DEPTH = 25
LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11"
SAMPLE_RATE = 48000
# afftdn emits the signal one 25 ms window late at the working sample rate.
DENOISE_DELAY = SAMPLE_RATE // 40
MEASUREMENTS = {
    "input_i": ("measured_I", -99, 0),
    "input_lra": ("measured_LRA", 0, 99),
    "input_tp": ("measured_TP", -99, 99),
    "input_thresh": ("measured_thresh", -99, 0),
    "target_offset": ("offset", -99, 99),
}


async def measure(source, prefix, log_path):
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg is unavailable.")
    with log_path.open("wb") as log:
        await ffmpeg.run_process(
            executable,
            [
                "-hide_banner",
                "-nostdin",
                "-nostats",
                "-i",
                str(source),
                "-af",
                ",".join([*prefix, f"{LOUDNESS}:print_format=json"]),
                "-f",
                "null",
                "-",
            ],
            stderr=log,
        )
    with log_path.open("rb") as log:
        log.seek(max(0, log_path.stat().st_size - 8192))
        tail = log.read()
    start, end = tail.rfind(b"{"), tail.rfind(b"}")
    if not 0 <= start < end:
        raise RuntimeError("FFmpeg loudness measurements are unavailable.")
    data = json.loads(tail[start : end + 1])
    values = {}
    for field, (name, lower, upper) in MEASUREMENTS.items():
        value = float(data[field])
        if not math.isfinite(value) or not lower <= value <= upper:
            # Silence and audio below the loudness gate have no usable measurement.
            return None
        values[name] = value
    return values


def normalization_filter(measured):
    options = [f"{name}={value}" for name, value in measured.items()]
    return ":".join([LOUDNESS, *options, "linear=true"])


def pause_filter(measured, pauses):
    """Shorten long pauses, judged against how loud the recording is."""
    longest = PAUSES[pauses]
    threshold = f"{min(-30, max(-65, measured['measured_I'] - PAUSE_DEPTH)):.1f}dB"
    return (
        f"silenceremove=start_periods=1:start_silence={longest}:start_threshold={threshold}"
        f":stop_periods=-1:stop_duration={longest}:stop_threshold={threshold}"
    )


async def enhance(*, file, clip_id, noise, normalize, pauses="off"):
    upload = None
    async with ffmpeg.slots:
        try:
            if file is not None:
                upload = await converter.upload(file)
                if not upload["audio"]:
                    raise ValueError("No audio stream")
                source = converter.folder(upload["id"]) / "source"
                name = upload["name"]
            else:
                clip = studio_audio.detail(clip_id)
                source = studio_audio.folder(clip_id) / "audio.wav"
                if clip["duration"] > 1800:
                    raise ValueError("Audio clip is too long")
                name = clip["text"]

            with tempfile.TemporaryDirectory(
                prefix=".enhance-", dir=studio_audio.ensure_root()
            ) as staging:
                staged = Path(staging) / "clip"
                staged.mkdir()
                original = staged / "original.wav"
                await ffmpeg.run(
                    [
                        "-protocol_whitelist",
                        "file,pipe",
                        "-format_whitelist",
                        converter.DEMUXERS,
                        "-i",
                        str(source),
                        "-map",
                        "0:a:0",
                        "-map_metadata",
                        "-1",
                        "-t",
                        "1800",
                        "-af",
                        "aformat=channel_layouts=mono|stereo",
                        "-ar",
                        str(SAMPLE_RATE),
                        "-c:a",
                        "pcm_s16le",
                        str(original),
                    ]
                )
                with wave.open(str(original), "rb") as audio:
                    frames = audio.getnframes()
                if not frames:
                    raise ValueError("Empty audio clip")

                reduction = NOISE_REDUCTION[noise]
                filters = []
                if reduction:
                    filters.extend(
                        [
                            f"apad=pad_len={DENOISE_DELAY}",
                            f"afftdn=nr={reduction}",
                            f"atrim=start_sample={DENOISE_DELAY}",
                            "asetpts=PTS-STARTPTS",
                        ]
                    )
                measured = (
                    await measure(original, filters, Path(staging) / "measure.log")
                    if normalize or pauses != "off"
                    else None
                )
                shorten = bool(measured) and pauses != "off"
                if shorten:
                    filters.append(pause_filter(measured, pauses))
                if measured and normalize:
                    filters.append(normalization_filter(measured))
                filters.append(f"aresample={SAMPLE_RATE}")
                if not shorten:
                    filters.extend([f"apad=whole_len={frames}", f"atrim=end_sample={frames}"])
                await ffmpeg.run(
                    [
                        "-i",
                        str(original),
                        "-af",
                        ",".join(filters),
                        "-c:a",
                        "pcm_s16le",
                        str(staged / "audio.wav"),
                    ]
                )
                with wave.open(str(staged / "audio.wav"), "rb") as audio:
                    enhanced_frames = audio.getnframes()
                if not enhanced_frames:
                    raise ValueError("Empty enhanced clip")
                return studio_audio.publish(
                    staged,
                    f"{name} (enhanced)",
                    "",
                    enhanced_frames / SAMPLE_RATE,
                    normalized=bool(measured and normalize),
                    original_duration=frames / SAMPLE_RATE,
                )
        finally:
            if upload is not None:
                shutil.rmtree(converter.folder(upload["id"]), ignore_errors=True)

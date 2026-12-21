"""Local noise reduction and loudness normalization for Studio audio."""

import json
import math
import shutil
import tempfile
import wave
from pathlib import Path

from app.services.media import converter, ffmpeg, studio_audio

NOISE_REDUCTION = {"off": 0, "light": 6, "medium": 12, "strong": 18}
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
    options = []
    for field, (name, lower, upper) in MEASUREMENTS.items():
        value = float(data[field])
        if not math.isfinite(value) or not lower <= value <= upper:
            # Silence and audio below the loudness gate have no usable measurement.
            return None
        options.append(f"{name}={value}")
    return ":".join([LOUDNESS, *options, "linear=true"])


async def enhance(*, file, clip_id, noise, normalize):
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
                normalization = (
                    await measure(original, filters, Path(staging) / "measure.log")
                    if normalize
                    else None
                )
                if normalization:
                    filters.append(normalization)
                filters.extend(
                    [
                        f"aresample={SAMPLE_RATE}",
                        f"apad=whole_len={frames}",
                        f"atrim=end_sample={frames}",
                    ]
                )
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
                return studio_audio.publish(
                    staged,
                    f"{name} (enhanced)",
                    "",
                    frames / SAMPLE_RATE,
                    normalized=bool(normalization),
                )
        finally:
            if upload is not None:
                shutil.rmtree(converter.folder(upload["id"]), ignore_errors=True)

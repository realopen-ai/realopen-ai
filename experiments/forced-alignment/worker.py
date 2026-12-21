#!/usr/bin/env python3
"""One fresh-process alignment measurement. Invoked by benchmark_qwen3.py."""

import html
import json
import math
import os
import platform
import re
import resource
import statistics
import sys
import time
from pathlib import Path


def validate(items, text, duration):
    invalid = []
    zeros = overlaps = 0
    previous_start = previous_end = 0
    for index, item in enumerate(items):
        start, end = item["start"], item["end"]
        if (
            not math.isfinite(start)
            or not math.isfinite(end)
            or start < 0
            or end < start
            or end > duration + 0.15
            or start < previous_start
        ):
            invalid.append(index)
        zeros += int(end == start)
        overlaps += int(start + 0.01 < previous_end)
        previous_start, previous_end = start, end
    tokens = lambda value: re.findall(r"\w+", value.casefold())
    text_matches = tokens(" ".join(item["text"] for item in items)) == tokens(text)
    return {
        "valid": bool(items) and not invalid and text_matches,
        "invalid_indices": invalid,
        "normalized_text_matches": text_matches,
        "zero_duration_words": zeros,
        "overlapping_words": overlaps,
        "word_count": len(items),
        "max_end_seconds": max((item["end"] for item in items), default=0),
        "accuracy_note": "Structural checks only; no human-annotated word-boundary ground truth.",
    }


def timestamp(seconds, separator):
    value = round(seconds * 1000)
    hours, value = divmod(value, 3600000)
    minutes, value = divmod(value, 60000)
    seconds, milliseconds = divmod(value, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{milliseconds:03d}"


def review(directory, spec, items):
    audio = html.escape(os.path.relpath(spec["audio"], directory), quote=True)
    payload = json.dumps(items, ensure_ascii=True, allow_nan=False).replace(
        "<", "\\u003c"
    )
    page = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Alignment review</title>
<style>body{max-width:960px;margin:32px auto;padding:0 20px;font:16px system-ui;background:#121216;color:#eee}audio{width:100%;position:sticky;top:0}#words{line-height:2.3;margin:24px 0}button{font:inherit;border:0;border-radius:4px;background:#25252b;color:inherit;margin:2px;padding:2px 5px}button.active{background:#975b00}table{width:100%;border-collapse:collapse}td{padding:5px;border-bottom:1px solid #333}p{color:#aaa}</style>
<h1>Forced alignment review</h1><p>Click a word to seek. Listen for offsets, drift, repeated words, and timing around pauses. Structural validity does not establish timestamp accuracy.</p>
<audio id="audio" controls src="AUDIO"></audio><div id="words"></div><table><thead><tr><th>Word</th><th>Start (s)</th><th>End (s)</th></tr></thead><tbody id="rows"></tbody></table>
<script>const items=PAYLOAD;const audio=document.getElementById('audio');const words=document.getElementById('words');const rows=document.getElementById('rows');
for(const item of items){const button=document.createElement('button');button.textContent=item.text;button.addEventListener('click',()=>{audio.currentTime=item.start;});words.appendChild(button);const row=document.createElement('tr');for(const value of [item.text,item.start.toFixed(3),item.end.toFixed(3)]){const cell=document.createElement('td');cell.textContent=value;row.appendChild(cell);}rows.appendChild(row);}
audio.addEventListener('timeupdate',()=>{[...words.children].forEach((button,index)=>button.classList.toggle('active',items[index].start<=audio.currentTime&&audio.currentTime<items[index].end));});</script></html>"""
    (directory / "review.html").write_text(
        page.replace("AUDIO", audio).replace("PAYLOAD", payload)
    )
    for format, separator in (("srt", ","), ("vtt", ".")):
        blocks = []
        for index in range(0, len(items), 6):
            group = items[index : index + 6]
            start, end = group[0]["start"], max(item["end"] for item in group)
            if end > start and math.isfinite(start) and math.isfinite(end):
                content = html.escape(
                    " ".join(item["text"] for item in group), quote=False
                )
                blocks.append(
                    f"{len(blocks) + 1}\n{timestamp(start, separator)} --> {timestamp(end, separator)}\n{content}\n"
                )
        (directory / f"preview.{format}").write_text(
            ("WEBVTT\n\n" if format == "vtt" else "") + "\n".join(blocks)
        )


def main(directory):
    spec = json.loads((directory / "input.json").read_text())

    def phase(name):
        (directory / "phase.json").write_text(json.dumps({"phase": name}))
        print(name, flush=True)

    phase("Importing MLX runtime")
    began = time.perf_counter()
    import mlx.core as mx
    from mlx_audio.stt import load

    imports = time.perf_counter() - began
    if not mx.metal.is_available():
        raise RuntimeError(
            "Metal GPU is unavailable; run the experiment on native Apple Silicon"
        )
    mx.set_cache_limit(256 * 1024**2)
    mx.reset_peak_memory()
    phase("Loading pinned local aligner weights")
    began = time.perf_counter()
    model = load(spec["model"])
    mx.eval(model.parameters())
    mx.synchronize()
    loading = time.perf_counter() - began
    load_peak = mx.get_peak_memory()
    timings = []
    peaks = []
    items = []
    for repeat in range(spec["repeats"]):
        phase(f"Alignment {repeat + 1}/{spec['repeats']}")
        mx.reset_peak_memory()
        began = time.perf_counter()
        result = model.generate(
            audio=spec["audio"], text=spec["text"], language=spec["language"]
        )
        mx.synchronize()
        items = [
            {
                "text": str(item.text),
                "start": float(item.start_time),
                "end": float(item.end_time),
            }
            for item in result
        ]
        elapsed = time.perf_counter() - began
        timings.append(elapsed)
        peaks.append(mx.get_peak_memory())
        (directory / f"alignment-{repeat + 1:02d}.json").write_text(
            json.dumps(items, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() != "Darwin":
        peak_rss *= 1024
    warm = statistics.median(timings[1:])
    report = {
        "import_seconds": imports,
        "load_seconds": loading,
        "alignment_seconds": timings,
        "warm_median_seconds": warm,
        "warm_real_time_factor": warm / spec["duration"],
        "audio_seconds_per_wall_second": spec["duration"] / warm,
        "first_request_seconds": imports + loading + timings[0],
        "process_peak_rss_bytes": peak_rss,
        "model_load_peak_mlx_bytes": load_peak,
        "alignment_peak_mlx_bytes": peaks,
        "peak_mlx_bytes": max([load_peak, *peaks]),
        "validation": validate(items, spec["text"], spec["duration"]),
        "notes": [
            "Fresh process; operating-system file caches are not flushed.",
            "Alignment timings include WAV loading and synchronized MLX inference.",
            "RSS and MLX allocations are different views of unified memory; do not add them.",
            "No ASR model is loaded: the correct transcript is supplied.",
        ],
    }
    (directory / "result.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    review(directory, spec, items)
    phase("Complete")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

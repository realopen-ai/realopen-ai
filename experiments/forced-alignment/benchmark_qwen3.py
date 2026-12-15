#!/usr/bin/env python3
"""Isolated Apple Silicon alignment experiment; no arguments only prints usage."""

import argparse
import json
import math
import os
import platform
import signal
import statistics
import subprocess
import sys
import time
import wave
from datetime import UTC, datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = PROJECT / "data/experiments/qwen3-forced-aligner"
MODELS = {
    8: (
        "mlx-community/Qwen3-ForcedAligner-0.6B-8bit",
        "0e1a68e91d815300c7c9754b2a7639378b23db15",
    ),
    4: (
        "mlx-community/Qwen3-ForcedAligner-0.6B-4bit",
        "2f652af86ae0c73fe189b9429225c908ce4bf020",
    ),
}
LANGUAGES = {
    name.casefold(): name
    for name in (
        "Chinese",
        "Cantonese",
        "English",
        "French",
        "German",
        "Italian",
        "Japanese",
        "Korean",
        "Portuguese",
        "Russian",
        "Spanish",
    )
}
GIB = 1024**3
PASSAGE = (
    "The small red boat moves slowly across the quiet lake. "
    "Morning light reaches the shore and the trees cast long shadows on the water. "
    "A woman walks along the wooden bridge and stops to watch the birds. "
    "She opens her notebook and writes a short message for her friend. "
    "After a brief pause she closes the notebook and continues toward the village. "
    "The wind becomes softer and the sound of the river fades into the distance."
)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def language(value):
    name = LANGUAGES.get(value.casefold())
    if name is None:
        raise argparse.ArgumentTypeError(
            "This checkpoint supports: " + ", ".join(LANGUAGES.values())
        )
    return name


def runtime(root):
    return root / "runtime/bin/python"


def environment(root):
    return {
        **os.environ,
        "HF_HOME": str(root / "hf-cache"),
        "TOKENIZERS_PARALLELISM": "false",
        "HF_HUB_DISABLE_XET": "1",
    }


def prepare(root, bits):
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("The MLX benchmark requires Apple Silicon macOS")
    root.mkdir(parents=True, exist_ok=True)
    python = runtime(root)
    if not python.is_file():
        subprocess.run(
            [sys.executable, "-m", "venv", str(root / "runtime")], check=True
        )
    subprocess.run(
        [str(python), "-m", "pip", "install", "--upgrade", "pip"], check=True
    )
    requirements = Path(__file__).with_name("requirements.txt")
    subprocess.run(
        [str(python), "-m", "pip", "install", "-r", str(requirements)], check=True
    )
    freeze = subprocess.check_output(
        [str(python), "-m", "pip", "freeze", "--all"], text=True
    )
    (root / "requirements.lock.txt").write_text(freeze)
    repo, revision = MODELS[bits]
    model = root / "models" / f"qwen3-aligner-{bits}bit"
    code = (
        "import sys; from huggingface_hub import snapshot_download; "
        "snapshot_download(repo_id=sys.argv[1],revision=sys.argv[2],local_dir=sys.argv[3],"
        "allow_patterns=['*.json','*.safetensors','*.txt','*.model','*.jinja'])"
    )
    subprocess.run(
        [str(python), "-c", code, repo, revision, str(model)],
        env=environment(root),
        check=True,
    )
    write(model / "experiment-revision.json", {"repo": repo, "revision": revision})
    print(f"Prepared {repo}; runtime and weights stay under {root}", flush=True)


def normalize(source, target):
    if not source.is_file():
        raise ValueError("Audio input must be an existing local file")
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(source),
        ],
        text=True,
    )
    duration = float(json.loads(probe).get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or not 0 < duration <= 300:
        raise ValueError("Use non-empty audio up to five minutes long")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-t",
            "300.01",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        check=True,
        timeout=120,
    )
    with wave.open(str(target), "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
        if not 0 < duration <= 300:
            raise ValueError("Decoded audio exceeds the benchmark limit")
    return duration


def speak(text, path, voice):
    text_path = path.with_suffix(".txt")
    text_path.write_text(text)
    intermediate = path.with_suffix(".aiff")
    subprocess.run(
        [
            "say",
            "-v",
            voice,
            "-r",
            "150",
            "-f",
            str(text_path),
            "-o",
            str(intermediate),
        ],
        check=True,
        timeout=120,
    )
    normalize(intermediate, path)
    intermediate.unlink()


def fixtures(output, args):
    target = output / "inputs"
    target.mkdir()
    if args.audio:
        text = args.text_file.read_text().strip()
        if not text or len(text) > 100000:
            raise ValueError("Supply a non-empty transcript under 100,000 characters")
        audio = target / "custom.wav"
        duration = normalize(args.audio.resolve(), audio)
        (target / "custom.txt").write_text(text)
        return [
            {"name": "custom", "audio": str(audio), "text": text, "duration": duration}
        ]
    if args.language != "English":
        raise ValueError(
            "Built-in fixtures are English; use --audio and --text-file for other languages"
        )
    cases = []
    for name in args.cases:
        if name == "pauses":
            parts = [
                "The red boat reaches the shore.",
                "A woman closes her notebook and walks toward the village.",
            ]
            ranges = []
            audio = target / "pauses.wav"
            with wave.open(str(audio), "wb") as joined:
                joined.setnchannels(1)
                joined.setsampwidth(2)
                joined.setframerate(16000)
                elapsed = 0
                for index, text in enumerate(parts):
                    path = target / f"pause-part-{index}.wav"
                    speak(text, path, args.voice)
                    with wave.open(str(path), "rb") as source:
                        frames = source.readframes(source.getnframes())
                    duration = len(frames) / 32000
                    ranges.append(
                        {"start": elapsed, "end": elapsed + duration, "text": text}
                    )
                    joined.writeframesraw(frames)
                    elapsed += duration
                    if index == 0:
                        joined.writeframesraw(bytes(32000 * 2))
                        elapsed += 2
            text = " ".join(parts)
            (target / "pauses.txt").write_text(text)
            cases.append(
                {
                    "name": name,
                    "audio": str(audio),
                    "text": text,
                    "duration": elapsed,
                    "phrase_ranges": ranges,
                }
            )
        else:
            text = (
                PASSAGE.split(". ")[0] + "."
                if name == "short"
                else PASSAGE
                if name == "medium"
                else " ".join([PASSAGE] * 2)
            )
            audio = target / f"{name}.wav"
            speak(text, audio, args.voice)
            with wave.open(str(audio), "rb") as source:
                duration = source.getnframes() / source.getframerate()
            cases.append(
                {"name": name, "audio": str(audio), "text": text, "duration": duration}
            )
    return cases


def stop_reason(*, available, rss, swap_growth, elapsed, args):
    if available < args.min_available_gib * GIB:
        return "system available memory below configured floor"
    if rss > args.max_rss_gib * GIB:
        return "process-tree RSS exceeded configured ceiling"
    if swap_growth > GIB:
        return "system swap-out grew by more than 1 GiB"
    if elapsed > args.timeout:
        return "worker timeout"
    return None


def monitor(command, output, args, env):
    import psutil

    started = time.monotonic()
    baseline_swap = psutil.swap_memory().sout
    peak = 0
    minimum = psutil.virtual_memory().available
    reason = None
    with (output / "run.log").open("w") as log:
        process = subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
        try:
            while process.poll() is None:
                try:
                    parent = psutil.Process(process.pid)
                    rss = sum(
                        p.memory_info().rss
                        for p in [parent, *parent.children(recursive=True)]
                        if p.is_running()
                    )
                except psutil.NoSuchProcess:
                    rss = 0
                available = psutil.virtual_memory().available
                peak, minimum = max(peak, rss), min(minimum, available)
                reason = stop_reason(
                    available=available,
                    rss=rss,
                    swap_growth=psutil.swap_memory().sout - baseline_swap,
                    elapsed=time.monotonic() - started,
                    args=args,
                )
                if reason:
                    break
                time.sleep(0.1)
        except KeyboardInterrupt:
            reason = "interrupted by user"
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
    result = {
        "exit_code": process.wait(),
        "stop_reason": reason,
        "peak_sampled_tree_rss_bytes": peak,
        "min_system_available_bytes": minimum,
        "wall_seconds": time.monotonic() - started,
    }
    write(output / "monitor.json", result)
    return result


def run(args):
    root = args.root.resolve()
    python = runtime(root)
    repo, revision = MODELS[args.bits]
    model = root / "models" / f"qwen3-aligner-{args.bits}bit"
    manifest = model / "experiment-revision.json"
    if (
        not python.is_file()
        or not manifest.is_file()
        or json.loads(manifest.read_text()).get("revision") != revision
    ):
        raise RuntimeError("Run this script with --prepare first")
    # The outer launcher remains stdlib-only; measurements use the prepared environment.
    if sys.prefix != str(root / "runtime"):
        subprocess.run(
            [str(python), str(Path(__file__).resolve()), *sys.argv[1:]], check=True
        )
        return
    import psutil

    if psutil.virtual_memory().available < args.min_available_gib * GIB:
        raise RuntimeError(
            "Available memory is already below the guard; close other heavy applications and retry"
        )
    output = root / "runs" / datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    output.mkdir(parents=True)
    print(f"Results: {output}", flush=True)
    cases = fixtures(output, args)
    write(output / "fixtures.json", cases)
    summary = {
        "model": repo,
        "revision": revision,
        "language": args.language,
        "repeats": args.repeats,
        "runtime_lock": str(root / "requirements.lock.txt"),
        "cases": [],
        "hardware": {
            "cpu": subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip(),
            "memory_bytes": psutil.virtual_memory().total,
        },
    }
    env = {
        **environment(root),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
    }
    for case in cases:
        directory = output / case["name"]
        directory.mkdir()
        write(
            directory / "input.json",
            {
                **case,
                "model": str(model),
                "language": args.language,
                "repeats": args.repeats,
            },
        )
        print(f"Aligning {case['name']}: {case['duration']:.2f}s audio", flush=True)
        guard = monitor(
            [str(python), str(Path(__file__).with_name("worker.py")), str(directory)],
            directory,
            args,
            env,
        )
        result = (
            json.loads((directory / "result.json").read_text())
            if (directory / "result.json").is_file()
            else {}
        )
        summary["cases"].append(
            {
                "name": case["name"],
                "duration": case["duration"],
                "monitor": guard,
                "result": result,
            }
        )
        write(output / "summary.json", summary)
        if guard["stop_reason"] or guard["exit_code"]:
            tail = "\n".join((directory / "run.log").read_text().splitlines()[-12:])
            raise RuntimeError(
                f"{guard['stop_reason'] or 'Worker failed'}; see {directory / 'run.log'}\n{tail}"
            )
        timings = result["alignment_seconds"]
        warm = statistics.median(timings[1:])
        print(
            f"  load {result['load_seconds']:.2f}s; first align {timings[0]:.3f}s; warm median {warm:.3f}s; "
            f"peak RSS {max(guard['peak_sampled_tree_rss_bytes'], result['process_peak_rss_bytes']) / GIB:.2f} GiB; "
            f"MLX peak {result['peak_mlx_bytes'] / GIB:.2f} GiB; valid={result['validation']['valid']}",
            flush=True,
        )
    print(f"Benchmark complete: {output / 'summary.json'}", flush=True)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    mode = result.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--run", action="store_true")
    result.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    result.add_argument("--bits", type=int, choices=MODELS, default=8)
    result.add_argument("--audio", type=Path)
    result.add_argument("--text-file", type=Path)
    result.add_argument("--language", type=language, default="English")
    result.add_argument("--voice", default="Samantha")
    result.add_argument(
        "--cases",
        nargs="+",
        choices=("short", "medium", "long", "pauses"),
        default=["short", "medium", "long", "pauses"],
    )
    result.add_argument("--repeats", type=int, default=4)
    result.add_argument("--min-available-gib", type=float, default=1)
    result.add_argument("--max-rss-gib", type=float, default=8)
    result.add_argument("--timeout", type=float, default=300)
    return result


def main():
    cli = parser()
    args = cli.parse_args()
    if bool(args.audio) != bool(args.text_file):
        cli.error("Use --audio and --text-file together")
    if (
        args.repeats < 2
        or args.min_available_gib <= 0
        or args.max_rss_gib <= 0
        or args.timeout <= 0
    ):
        cli.error("Use at least two repeats and positive guard limits")
    if args.prepare:
        prepare(args.root.resolve(), args.bits)
    elif args.run:
        run(args)
    else:
        cli.print_help()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Benchmark failed: {error}", file=sys.stderr)
        sys.exit(1)

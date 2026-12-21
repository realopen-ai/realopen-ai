"""Shared Diffusers suite orchestration and report generation."""

import csv
import html
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
BENCHMARK = Path(__file__).with_name("benchmark_diffusers.py")


def write_reports(output, results, settings):
    payload = {
        "settings": settings,
        "results": results,
        "memory_note": "Metal and process RSS measurements overlap; do not add them.",
    }
    temporary = output / "suite.json.part"
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(output / "suite.json")
    with (output / "summary.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "case",
                "seed",
                "status",
                "processing_seconds",
                "generation_seconds",
                "cumulative_phase_peak_metal_driver_gb",
                "prompt",
            ]
        )
        for result in results:
            writer.writerow(
                [
                    result["id"],
                    result.get("seed", settings["seed"]),
                    result["status"],
                    result.get("total_seconds", ""),
                    result.get("generation_seconds", ""),
                    result.get("peak_metal_driver_gb", ""),
                    result["prompt"],
                ]
            )
    cards = []
    for result in results:
        case_id = result["id"]
        media = (
            f'<a href="{case_id}/image.png"><img loading="lazy" src="{case_id}/image.png" alt="{html.escape(result["title"], quote=True)}"></a>'
            if result["status"] == "complete"
            else f"<p>{html.escape(result['status'])}</p>"
        )
        metrics = (
            f"{result['total_seconds']:.1f}s processing · {result['generation_seconds']:.1f}s generation · "
            f"{result['peak_metal_driver_gb']:.2f} GB peak Metal driver"
            if result["status"] == "complete"
            else result.get("error", "")
        )
        cards.append(
            f"<article><h2>{html.escape(result['title'])}</h2>{media}"
            f"<p>{html.escape(metrics)}</p><p>{html.escape(result['prompt'])}</p>"
            f"<p><strong>Check:</strong> {html.escape(result['check'])}</p>"
            '<a href="run.log">Batch run log</a></article>'
        )
    (output / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Z-Image style tests</title><style>body{margin:24px;background:#151518;color:#eee;"
        "font:16px/1.5 system-ui}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));"
        "gap:24px}article{padding:20px;background:#232329;border-radius:12px}img{width:100%;height:auto;"
        "border-radius:8px}a{color:#a9cbff}h2{margin-top:0}p{overflow-wrap:anywhere}</style>"
        f"<h1>{html.escape(settings.get('title', 'Z-Image Q8 + Quanto INT8 style tests'))}</h1>"
        f"<p>{settings['size']}×{settings['size']} · {settings['steps']} steps · seeds {html.escape(str(settings.get('seeds', settings['seed'])))}. "
        "All prompts are encoded first; the encoder exits before the image model loads once. Per-image processing excludes shared loading. Memory is the cumulative phase peak through that image; values overlap, so do not sum them.</p>"
        "<p>Inspect the images at full size. This gallery does not automatically score image quality.</p><main>"
        + "".join(cards)
        + "</main></html>"
    )


def stop_process_group(child):
    # Stop both the benchmark parent and its active ML worker on Ctrl+C/timeout.
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()


def cached_result(folder, case, settings):
    image = folder / "image.png"
    report = folder / "benchmark.json"
    if not image.exists() or not report.exists():
        return None
    data = json.loads(report.read_text())
    expected = {
        "prompt": case[2],
        "seed": settings["seed"],
        "size": settings["size"],
        "scheduler_steps": settings["steps"],
    }
    if any(data.get(key) != value for key, value in expected.items()):
        raise ValueError(f"Existing settings differ in {folder}. Choose a new --output folder.")
    if image.stat().st_size == 0:
        return None
    phases = data["phases"]
    generation = next(phase for phase in phases if phase["phase"] == "generate")
    encode = next(phase for phase in phases if phase["phase"] == "encode")
    processing = encode["timings"]["encode_seconds"] + generation["timings"]["generation_seconds"]
    return {
        "total_seconds": round(processing, 2),
        "generation_seconds": round(generation["timings"]["generation_seconds"], 2),
        "peak_metal_driver_gb": round(
            max(phase["memory"]["metal_driver_bytes"] for phase in phases) / 1e9, 3
        ),
    }


def run_suite(args, cases):
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    settings = {
        "seed": args.seed,
        "size": args.size,
        "steps": args.steps,
        "bundle": str(args.bundle),
    }
    settings["title"] = getattr(args, "title", "Z-Image Q8 + Quanto INT8 style tests")
    case_seeds = getattr(args, "case_seeds", {})
    if case_seeds:
        settings["seeds"] = sorted(set(case_seeds.values()))

    def case_settings(case):
        return {**settings, "seed": case_seeds.get(case[0], args.seed)}

    results = []
    pending = []
    print(
        f"Results and gallery: {output}\nAll prompts encode first, then the image model loads once. "
        f"{len(cases)} images selected. At 512×512, allow roughly 1–2½ minutes per image; actual time varies.",
        flush=True,
    )
    for case in cases:
        case_id, title, prompt, check = case
        folder = output / case_id
        folder.mkdir(exist_ok=True)
        cached = cached_result(folder, case, case_settings(case))
        result = {
            "id": case_id,
            "title": title,
            "prompt": prompt,
            "check": check,
            "seed": case_settings(case)["seed"],
            "status": "pending",
        }
        results.append(result)
        if cached:
            result.update(status="complete", **cached)
            print(f"Reusing: {title}", flush=True)
        else:
            pending.append(case)
    write_reports(output, results, settings)

    def refresh():
        for case in pending:
            result = next(item for item in results if item["id"] == case[0])
            if result["status"] == "complete":
                continue
            cached = cached_result(output / case[0], case, case_settings(case))
            if cached:
                result.update(status="complete", **cached)
                print(
                    f"Completed: {case[1]} ({result['total_seconds']:.1f}s processing)", flush=True
                )
        write_reports(output, results, settings)

    if pending:
        jobs = output / "batch-jobs.json"
        jobs.write_text(
            json.dumps(
                [
                    {"id": case[0], "prompt": case[2], "seed": case_settings(case)["seed"]}
                    for case in pending
                ],
                indent=2,
            )
            + "\n"
        )
        command = [
            sys.executable,
            str(BENCHMARK),
            "--bundle",
            str(args.bundle),
            "--output",
            str(output),
            "--jobs",
            str(jobs),
            "--size",
            str(args.size),
            "--steps",
            str(args.steps),
            "--seed",
            str(args.seed),
        ]
        print(
            f"Running {len(pending)} prompts. Detailed progress: {output / 'run.log'}", flush=True
        )
        with (output / "run.log").open("w") as log:
            child = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
            )
            deadline = time.monotonic() + 1200 + 600 * len(pending)
            try:
                while True:
                    try:
                        child.wait(timeout=2)
                        break
                    except subprocess.TimeoutExpired:
                        refresh()
                        if time.monotonic() > deadline:
                            raise TimeoutError("Batch test exceeded its time limit.")
                refresh()
            except BaseException as exc:
                stop_process_group(child)
                refresh()
                for result in results:
                    if result["status"] != "complete":
                        result.update(
                            status="interrupted"
                            if isinstance(exc, KeyboardInterrupt)
                            else "failed",
                            error=type(exc).__name__,
                        )
                write_reports(output, results, settings)
                raise
        for result in results:
            if result["status"] != "complete":
                result.update(
                    status="failed", error=f"Batch exited {child.returncode}; see run.log."
                )
        write_reports(output, results, settings)
        if child.returncode:
            print(
                f"Batch exited {child.returncode}; completed images were preserved. See {output / 'run.log'}.",
                flush=True,
            )
    failed = sum(result["status"] != "complete" for result in results)
    print(
        f"\nFinished: {len(results) - failed}/{len(results)} successful.\nGallery: {output / 'index.html'}\nSummary: {output / 'summary.csv'}",
        flush=True,
    )
    return 1 if failed else 0

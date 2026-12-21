"""Offline configurable MLX quality cases: encode all prompts, release encoder, generate.

Run: python3 experiments/image-generation/run_suite.py --engine mlx
List prompts: python3 experiments/image-generation/run_suite.py --engine mlx --list
Resume: repeat with --output pointing to the printed suite directory.
Diffusion and decoding use native MFLUX; conditioning uses cached Quanto INT8.
"""

import argparse
import html
import json
import os
import subprocess
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
CASES = ()
CASE_SEEDS = {}


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".part")
    temp.write_text(json.dumps(value, indent=2) + "\n")
    temp.replace(path)


def gallery(output, settings):
    cards = []
    reports = []
    for case_id, title, prompt, criteria in CASES:
        folder = output / "images" / case_id
        report = (
            json.loads((folder / "benchmark.json").read_text())
            if (folder / "benchmark.json").is_file()
            else None
        )
        if report and (folder / "image.png").is_file():
            reports.append({"id": case_id, **report})
            media = f'<a href="images/{case_id}/image.png"><img loading="lazy" src="images/{case_id}/image.png" alt="{html.escape(title)}"></a>'
            status = f"{report['generation_seconds']:.1f}s generation + decoding; shared model load excluded."
        else:
            media = '<div class="pending">Not generated yet</div>'
            status = "Pending or interrupted; see generation.log."
        cards.append(
            f"<article><h2>{html.escape(title)}</h2>{media}<p>{html.escape(status)}</p>"
            f"<p><strong>Inspect:</strong> {html.escape(criteria)}</p><details><summary>Prompt</summary><p>{html.escape(prompt)}</p></details></article>"
        )
    write_json(
        output / "suite-report.json",
        {
            "settings": settings,
            "completed": len(reports),
            "total": len(CASES),
            "results": reports,
            "scope": "MLX diffusion and VAE; Quanto INT8 prompt conditioning. Native MFLUX noise and schedule, not the matched Diffusers diagnostic.",
        },
    )
    (output / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>MLX image quality suite</title><style>body{font:16px system-ui;background:#18181b;color:#eee;margin:24px;line-height:1.5}main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px}article{background:#252529;border-radius:12px;padding:16px}h2{font-size:19px}img{display:block;width:100%;height:auto}a{color:#acf}.pending{padding:80px 0;text-align:center;color:#aaa}@media(max-width:750px){main{grid-template-columns:1fr}}</style>"
        f"<h1>MLX quality suite · {len(reports)}/{len(CASES)} completed</h1><p>{settings['size']}×{settings['size']} · {settings['steps']} steps · seed {settings['seed']}.</p>"
        "<p>Configurable image quality cases. Native MFLUX diffusion and VAE, saved Quanto INT8 conditioning. No upscaling.</p>"
        "<p>All prompts are encoded before the diffusion model is loaded. Memory measurements are cumulative batch peaks, not independent per-image RAM.</p>"
        '<p><a href="encode.log">Encoder log</a> · <a href="generation.log">Generation log</a> · <a href="suite-report.json">Report</a></p>'
        f"<main>{''.join(cards)}</main></html>"
    )


def run_stage(command, log, timeout):
    print(f"Running stage; log: {log}", flush=True)
    with log.open("a") as stream:
        child = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        try:
            child.wait(timeout=timeout)
        except BaseException:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            raise
    if child.returncode:
        raise RuntimeError(
            f"Stage exited {child.returncode}. Completed images are preserved. See {log}"
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases-file", type=Path, required=True)
    p.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    p.add_argument("--output", type=Path)
    p.add_argument("--size", type=int, choices=(256, 512, 768, 1024), default=768)
    p.add_argument("--steps", type=int, choices=range(1, 51), default=9, metavar="1-50")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument(
        "--list", action="store_true", help="Print prompts without creating files or loading models"
    )
    a = p.parse_args()
    global CASES, CASE_SEEDS
    raw = json.loads(a.cases_file.read_text())
    CASES = tuple((c["id"], c["title"], c["prompt"], c["criteria"]) for c in raw)
    CASE_SEEDS = {c["id"]: c.get("seed", a.seed) for c in raw}
    if a.list:
        for case_id, title, prompt, criteria in CASES:
            print(f"{case_id}: {title}\n{prompt}\nInspect: {criteria}\n")
        return
    if not 0 <= a.seed < 2**63:
        p.error("--seed must be between 0 and 2**63 - 1")
    bundle = a.bundle.expanduser().resolve()
    experiment = bundle.parent / "mflux-z-image"
    encoder = bundle / ".quanto-runtime/bin/python"
    mlx = experiment / "runtime/bin/python"
    for required in (
        encoder,
        mlx,
        bundle / "text-encoder-quanto-int8",
        experiment / "transformer-mlx-q8/conversion.json",
    ):
        if not required.exists():
            p.error(
                f"Missing existing benchmark dependency: {required}. Prepare the single-image MFLUX benchmark first."
            )
    output = (
        (a.output or experiment / "results" / time.strftime("styles-%Y%m%d-%H%M%S"))
        .expanduser()
        .resolve()
    )
    output.mkdir(parents=True, exist_ok=True)
    settings = {
        "version": 1,
        "size": a.size,
        "steps": a.steps,
        "seed": a.seed,
        "cases": [{"id": i, "title": t, "prompt": q, "criteria": c} for i, t, q, c in CASES],
    }
    if len(set(CASE_SEEDS.values())) > 1:
        settings["case_seeds"] = CASE_SEEDS
    config = output / "suite.json"
    if config.exists() and json.loads(config.read_text()) != settings:
        p.error(
            "Existing suite has different prompts or settings. Choose a new --output directory."
        )
    write_json(config, settings)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    conditioning = output / "conditioning"
    conditioning.mkdir(exist_ok=True)
    pending_encodes = []
    pending_images = []
    for case_id, title, prompt, criteria in CASES:
        ref = conditioning / case_id
        ref.mkdir(exist_ok=True)
        write_json(
            ref / "benchmark.json",
            {
                "prompt": prompt,
                "seed": CASE_SEEDS[case_id],
                "size": a.size,
                "scheduler_steps": a.steps,
            },
        )
        if not (ref / "prompt.safetensors").is_file():
            pending_encodes.append(
                {"id": case_id, "prompt": prompt, "seed": CASE_SEEDS[case_id], "size": a.size}
            )
        dest = output / "images" / case_id
        if not ((dest / "image.png").is_file() and (dest / "benchmark.json").is_file()):
            pending_images.append({"reference": str(ref), "output": str(dest)})
    gallery(output, settings)
    print(f"Suite: {output}\nGallery: {output / 'index.html'}", flush=True)
    print(
        "All prompts encode first; encoder exits before MLX loads. No model downloads.", flush=True
    )
    try:
        if pending_encodes:
            jobs = output / "encode-jobs.json"
            write_json(jobs, pending_encodes)
            run_stage(
                [
                    str(encoder),
                    "-I",
                    str(Path(__file__).with_name("benchmark_diffusers.py")),
                    "--phase",
                    "encode",
                    "--bundle",
                    str(bundle),
                    "--output",
                    str(conditioning),
                    "--jobs",
                    str(jobs),
                    "--size",
                    str(a.size),
                    "--steps",
                    str(a.steps),
                    "--seed",
                    str(a.seed),
                ],
                output / "encode.log",
                2400,
            )
        if pending_images:
            jobs = output / "generation-jobs.json"
            write_json(jobs, pending_images)
            run_stage(
                [
                    str(mlx),
                    "-I",
                    str(Path(__file__).with_name("benchmark_mlx.py")),
                    "--worker",
                    "generate",
                    "--bundle",
                    str(bundle),
                    "--reference",
                    pending_images[0]["reference"],
                    "--output",
                    str(output / "images"),
                    "--batch-jobs",
                    str(jobs),
                    "--size",
                    str(a.size),
                    "--steps",
                    str(a.steps),
                ],
                output / "generation.log",
                2400 * len(pending_images),
            )
    finally:
        gallery(output, settings)
        print(f"Gallery: {output / 'index.html'}", flush=True)


if __name__ == "__main__":
    main()

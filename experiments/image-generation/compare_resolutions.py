#!/usr/bin/env python3
"""Generate one portrait prompt at 768² and 1024², compare three 4× upscalers.

Uses the existing downloaded Q8 + INT8 models. Downloads the 9 MB official SPAN
checkpoint on first use. Models run in separate processes to release memory.
Resume with --output pointing to the printed comparison folder.
"""

import argparse
import html
import json
import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
SIZES = tuple(
    json.loads((Path(__file__).with_name("suites") / "portrait.json").read_text())["sizes"]
)
PROMPT = json.loads((Path(__file__).with_name("suites") / "portrait.json").read_text())["cases"][0][
    "prompt"
]
METHODS = (
    ("lanczos", "Lanczos 4×"),
    ("realesrgan", "RealESRGAN_x4plus 4×"),
    ("span", "SPAN x4 ch48 (official checkpoint)"),
)


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, value):
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def png_size(path):
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"Invalid PNG: {path}")
    return list(struct.unpack(">II", header[16:24]))


def generation_complete(root, size, settings):
    folder = root / f"portrait-{size}"
    try:
        report = read_json(folder / "benchmark.json")
        expected = {
            "prompt": settings["prompt"],
            "seed": settings["seed"],
            "size": size,
            "scheduler_steps": settings["steps"],
        }
        if any(report.get(key) != value for key, value in expected.items()):
            raise ValueError(
                f"Existing generation settings differ in {folder}; choose a new --output."
            )
        return png_size(folder / "image.png") == [size, size]
    except FileNotFoundError:
        return False


def command_run(command, log, timeout):
    print(f"Running stage; progress log: {log}", flush=True)
    with log.open("w") as handle:
        child = subprocess.Popen(
            command, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True
        )
        try:
            child.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            raise
    if child.returncode:
        print(f"Stage exited {child.returncode}; keeping completed results. See {log}.", flush=True)
    return child.returncode


def render_gallery(root):
    from PIL import Image

    settings = read_json(root / "comparison.json")
    errors = settings.get("errors", [])
    sections = []
    records = []
    for size in SIZES:
        case_id = f"portrait-{size}"
        original = root / case_id / "image.png"
        if not generation_complete(root, size, settings):
            sections.append(
                f"<section><h2>{size}×{size}</h2><p>Generation did not complete. "
                '<a href="generation.log">Inspect generation log</a>. Completed results are preserved.</p></section>'
            )
            continue
        generation = read_json(root / case_id / "benchmark.json")
        gen_seconds = next(p for p in generation["phases"] if p["phase"] == "generate")["timings"][
            "generation_seconds"
        ]
        candidates = [("native", "Native", original, None)]
        lanczos = root / case_id / "lanczos-x4.png"
        with Image.open(original) as image:
            image.load()
            resize_started = time.monotonic()
            resized = image.resize((size * 4, size * 4), Image.Resampling.LANCZOS)
            resize_seconds = time.monotonic() - resize_started
            resized.save(lanczos)
            del resized
        candidates.append(("lanczos", "Lanczos 4×", lanczos, resize_seconds))
        for method, title in METHODS[1:]:
            directory = root / f"upscaled-{method}" / case_id
            path = directory / "image-x4.png"
            if path.is_file() and (directory / "upscale.json").is_file():
                meta = read_json(directory / "upscale.json")
                candidates.append((method, title, path, meta["record"]["upscale_seconds"]))
        full = []
        crops = []
        # Same normalized rectangle in every image, mapped exactly into its 4× output.
        box = (size // 4, size // 5, 3 * size // 4, 7 * size // 10)
        crop_dir = root / "gallery-crops" / case_id
        crop_dir.mkdir(parents=True, exist_ok=True)
        record = {"native_size": size, "generation_seconds": gen_seconds, "methods": []}
        for method, title, path, seconds in candidates:
            factor = 1 if method == "native" else 4
            with Image.open(path) as image:
                if image.size != (size * factor, size * factor):
                    raise ValueError(f"Unexpected output dimensions: {path}")
                crop = crop_dir / f"{method}.png"
                image.crop(tuple(value * factor for value in box)).save(crop)
            relative = path.relative_to(root).as_posix()
            crop_relative = crop.relative_to(root).as_posix()
            timing = "" if seconds is None else f" · {seconds:.2f}s"
            full.append(
                f'<figure><h3>{html.escape(title)}</h3><a href="{relative}"><img loading="lazy" src="{relative}" alt="{html.escape(title)}"></a>'
                f"<figcaption>{size * factor}×{size * factor}{timing}</figcaption></figure>"
            )
            crops.append(
                f'<figure><h3>{html.escape(title)}</h3><a href="{crop_relative}"><img loading="lazy" src="{crop_relative}" alt="Matched crop"></a></figure>'
            )
            record["methods"].append(
                {
                    "method": method,
                    "file": relative,
                    "seconds": seconds,
                    "output_size": size * factor,
                }
            )
        sections.append(
            f"<section><h2>Native {size}×{size} · generation {gen_seconds:.1f}s</h2>"
            '<h3>Whole image</h3><div class="grid">' + "".join(full) + "</div>"
            '<h3>Matched face/detail crops</h3><div class="grid">'
            + "".join(crops)
            + "</div></section>"
        )
        records.append(record)
    messages = "".join(f"<li>{html.escape(error)}</li>" for error in errors)
    (root / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Portrait resolution and upscaler comparison</title><style>body{margin:24px;font:16px/1.5 system-ui;background:#18181c;color:#eee}"
        "section{padding:20px;margin:24px 0;background:#25252c;border-radius:12px}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}"
        "figure{margin:0}img{width:100%;height:auto}h3{font-size:16px}a{color:#a9cfff}p{overflow-wrap:anywhere}"
        "@media(max-width:1000px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}"
        "@media(max-width:550px){.grid{grid-template-columns:1fr}}</style>"
        "<h1>Portrait: native resolution vs upscaling</h1>"
        f"<p>Seed {settings['seed']} · {settings['steps']} steps · {html.escape(settings['prompt'])}</p>"
        "<p>The prompt and seed match across resolutions; identity and composition may still change. "
        "All 4× methods within one row use the identical native image. Click images for full-size inspection. "
        "Crops cover the same source area, with no face restoration or diffusion refinement.</p>"
        "<p>SPAN uses the official x4 ch48 checkpoint, not a portrait-specific fine-tune. "
        "Lanczos timing covers resizing only; neural upscaler timings cover tiled inference and CPU transfer, excluding file saving.</p>"
        + ("<ul>" + messages + "</ul>" if errors else "")
        + "".join(sections)
        + "</html>"
    )
    write_json(root / "comparison-report.json", {"settings": settings, "resolutions": records})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Existing comparison folder resumes completed generations/upscales",
    )
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, choices=range(1, 51), default=9, metavar="1-50")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show plan without downloading or generating"
    )
    parser.add_argument("--gallery-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 0 <= args.seed < 2**63:
        parser.error("Seed must be between 0 and 2**63 - 1.")
    if args.dry_run:
        print(
            f"Prompt: {args.prompt}\nSeed: {args.seed}; steps: {args.steps}\n"
            "Generate 768×768 and 1024×1024 using one encoder load and one diffusion-model load.\n"
            "Then unload generation and upscale both with RealESRGAN, SPAN, and Lanczos.\n"
            "4× outputs: 3072×3072 and 4096×4096; gallery includes native images and matched crops."
        )
        return 0
    args.bundle = args.bundle.expanduser().resolve()
    args.output = (
        (
            args.output
            or args.bundle / "results" / ("portrait-resolutions-" + time.strftime("%Y%m%d-%H%M%S"))
        )
        .expanduser()
        .resolve()
    )
    args.output.mkdir(parents=True, exist_ok=True)
    if args.gallery_worker:
        render_gallery(args.output)
        return 0
    settings = {"prompt": args.prompt, "seed": args.seed, "steps": args.steps, "sizes": list(SIZES)}
    meta = args.output / "comparison.json"
    if meta.exists() and any(read_json(meta).get(key) != value for key, value in settings.items()):
        parser.error("Existing comparison settings differ; choose a new --output folder.")
    settings["errors"] = []
    write_json(meta, settings)
    print(
        f"Comparison: {args.output}\n1024×1024 may reach the Mac's memory limit; completed images will be kept.",
        flush=True,
    )
    pending = [size for size in SIZES if not generation_complete(args.output, size, settings)]
    if pending:
        jobs = args.output / "generation-jobs.json"
        write_json(
            jobs,
            [
                {"id": f"portrait-{size}", "prompt": args.prompt, "seed": args.seed, "size": size}
                for size in pending
            ],
        )
        command = [
            sys.executable,
            str(Path(__file__).with_name("benchmark_diffusers.py")),
            "--bundle",
            str(args.bundle),
            "--output",
            str(args.output),
            "--jobs",
            str(jobs),
            "--steps",
            str(args.steps),
        ]
        code = command_run(command, args.output / "generation.log", timeout=3000)
        if code:
            settings["errors"].append(
                "Generation did not fully complete. Inspect generation.log for the actual cause, including possible memory limits."
            )
    completed = [size for size in SIZES if generation_complete(args.output, size, settings)]
    if not completed:
        write_json(meta, settings)
        print(
            "No native portraits completed. Inspect generation.log; rerun with the same --output to retry.",
            flush=True,
        )
        return 1
    write_json(
        args.output / "suite.json",
        {
            "results": [
                {
                    "id": f"portrait-{size}",
                    "title": f"Portrait native {size}×{size}",
                    "prompt": args.prompt,
                    "status": "complete",
                }
                for size in completed
            ]
        },
    )
    for method in ("realesrgan", "span"):
        command = [
            sys.executable,
            str(Path(__file__).with_name("upscale.py")),
            "--model",
            method,
            "--bundle",
            str(args.bundle),
            "--source",
            str(args.output),
            "--output",
            str(args.output / f"upscaled-{method}"),
        ]
        if command_run(command, args.output / f"{method}.log", timeout=1800):
            settings["errors"].append(f"{method} did not fully complete; inspect {method}.log.")
    write_json(meta, settings)
    python = args.bundle.parent / "upscaling/runtime/bin/python"
    if not python.exists():
        print(
            "Upscaling runtime setup failed; native portraits are preserved. See the upscale logs.",
            flush=True,
        )
        return 1
    code = command_run(
        [
            str(python),
            "-I",
            str(Path(__file__).resolve()),
            "--gallery-worker",
            "--output",
            str(args.output),
        ],
        args.output / "gallery.log",
        timeout=300,
    )
    if code:
        return code
    print(f"\nGallery: {args.output / 'index.html'}\nReports and images: {args.output}", flush=True)
    return 1 if settings["errors"] or len(completed) != len(SIZES) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print(
            "\nStopped. Rerun with --output pointing to the same folder to resume.", file=sys.stderr
        )
        sys.exit(130)

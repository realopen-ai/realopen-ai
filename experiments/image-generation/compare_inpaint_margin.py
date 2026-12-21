"""Compare explicitly enlarged paste areas on saved ControlNet predictions, CPU only.

The added ring is editable in this experiment. Pixels outside each displayed
expanded boundary remain exact. No model inference, GPU use or downloads.
"""

import argparse
import html
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


feather = load("margin_feather", "compare_inpaint_feather.py")
colour = load("margin_colour", "compare_inpaint_colour.py")


def latest_run():
    root = feather.PROJECT / "data/model-tests/z-image-context-inpaint/results"
    runs = [
        p
        for p in root.glob("*")
        if (p / "experiment.json").is_file() and (p / "report.json").is_file()
    ]
    if not runs:
        raise ValueError(
            "No context experiment found; supply --run /path/to/completed/context/run."
        )
    return max(runs, key=lambda p: (p / "experiment.json").stat().st_mtime_ns)


def make_plan(run, margins):
    run = run.expanduser().resolve()
    settings = json.loads((run / "experiment.json").read_text())
    if settings.get("experiment") != "crop-context":
        raise ValueError("Select a completed crop/context experiment.")
    if (
        not margins
        or len(set(margins)) != len(margins)
        or any(type(m) is not int or not 0 <= m <= 64 for m in margins)
    ):
        raise ValueError("Choose unique integer margins from 0 to 64 original-resolution pixels.")
    margins = sorted({0, *margins})
    cases = []
    files = [
        run / name
        for name in ("source.png", "mask.png", "experiment.json", "transforms.json", "report.json")
    ]
    for job in settings["jobs"]:
        ident = job["id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", ident) or not (
            run / ident
        ).resolve().is_relative_to(run):
            raise ValueError("Invalid case path.")
        if not job.get("expand"):
            continue
        paths = [
            run / ident / name
            for name in ("mapped-raw.png", "generation-mask-original.png", "prediction/report.json")
        ]
        if not all(p.is_file() for p in paths):
            continue
        if max(margins) > job["expand"]:
            raise ValueError(f"Margin exceeds the saved generation expansion ({job['expand']}px).")
        files.extend(paths)
        cases.append(ident)
    if not cases:
        raise ValueError("No completed expanded-generation cases found.")
    return {
        "version": 1,
        "experiment": "explicit-paste-margin",
        "run": str(run),
        "cases": cases,
        "margins": margins,
        "prompt": settings["prompt"],
        "inputs_sha256": {str(p.relative_to(run)): feather.sha256(p) for p in files},
        "code_sha256": {
            name: feather.sha256(HERE / name)
            for name in (
                "compare_inpaint_margin.py",
                "compare_inpaint_colour.py",
                "compare_inpaint_feather.py",
            )
        },
        "method": "Square mask dilation at original resolution; expanded ring explicitly editable. Hard, 2px inward feather, and local colour correction + 2px feather. No pixels outside expanded boundary change.",
    }


def expanded_mask(mask, margin):
    from PIL import ImageFilter

    return mask.filter(ImageFilter.MaxFilter(2 * margin + 1)) if margin else mask.copy()


def overlay(source, original, allowed):
    import numpy as np
    from PIL import Image, ImageFilter

    original_pixels = np.array(original) >= 128
    allowed_pixels = np.array(allowed) >= 128
    pixels = np.array(source).astype(float)
    ring = allowed_pixels & ~original_pixels
    pixels[ring] = 0.65 * pixels[ring] + 0.35 * np.array([255, 64, 180])
    original_edge = original_pixels & (np.array(original.filter(ImageFilter.MinFilter(3))) < 128)
    allowed_edge = allowed_pixels & (np.array(allowed.filter(ImageFilter.MinFilter(3))) < 128)
    pixels[original_edge] = [0, 220, 255]
    pixels[allowed_edge] = [255, 225, 0]
    return Image.fromarray(np.rint(pixels).clip(0, 255).astype(np.uint8))


def process(plan, output):
    import numpy as np
    from PIL import Image
    from PIL import __version__ as pillow_version

    started = time.monotonic()
    run = Path(plan["run"])
    with Image.open(run / "source.png") as im:
        if im.width * im.height > 16_000_000:
            raise ValueError("Source exceeds 16 megapixels.")
        source = im.convert("RGB")
    with Image.open(run / "mask.png") as im:
        if im.size != source.size:
            raise ValueError("Source/mask dimensions differ.")
        original = im.convert("L").point(lambda v: 255 if v >= 128 else 0)
    if original.getbbox() is None:
        raise ValueError("Original mask is empty.")
    source_pixels = np.array(source)
    original_pixels = np.array(original) >= 128
    masks = {m: expanded_mask(original, m) for m in plan["margins"]}
    predictions = {}
    for case in plan["cases"]:
        with Image.open(run / case / "mapped-raw.png") as im:
            if im.size != source.size:
                raise ValueError(f"Prediction dimensions differ: {case}")
            predictions[case] = im.convert("RGB")
        with Image.open(run / case / "generation-mask-original.png") as im:
            if im.size != source.size:
                raise ValueError("Generation-mask dimensions differ.")
            generation_mask = np.array(im.convert("L")) >= 128
        for allowed in masks.values():
            if np.any((np.array(allowed) >= 128) & ~generation_mask):
                raise ValueError("Paste boundary exceeds saved generation mask.")
    output.mkdir(parents=True, exist_ok=True)
    source.save(output / "source.png")
    original.save(output / "original-mask.png")
    rows = []
    largest = masks[max(masks)].getbbox()
    crop = (
        max(0, largest[0] - 24),
        max(0, largest[1] - 24),
        min(source.width, largest[2] + 24),
        min(source.height, largest[3] + 24),
    )
    for margin, allowed in masks.items():
        allowed.save(output / f"allowed-{margin}px.png")
        overlay(source, original, allowed).save(output / f"boundary-{margin}px.png")
        mask = np.array(allowed) >= 128
        distance = feather.inward_distance(mask)
        for case, raw in predictions.items():
            raw_pixels = np.array(raw)
            _, field, _ = colour.correction_field(source_pixels, raw_pixels, mask)
            corrected = colour.corrected_prediction(raw_pixels, field, mask, distance)
            folder = output / case
            folder.mkdir(exist_ok=True)
            for method, pixels, width in (
                ("hard", raw_pixels, 0),
                ("feather2", raw_pixels, 2),
                ("local-feather2", corrected, 2),
            ):
                alpha = Image.fromarray(feather.inward_alpha(mask, distance, width))
                result = Image.composite(Image.fromarray(pixels), source, alpha)
                changed = np.any(np.array(result) != source_pixels, axis=2)
                outside = int(np.count_nonzero(changed & ~mask))
                if outside:
                    raise RuntimeError("Pixels outside displayed expanded boundary changed.")
                name = f"margin{margin}-{method}"
                result.save(folder / f"{name}.png")
                result.crop(crop).save(folder / f"{name}-crop.png")
                rows.append(
                    {
                        "case": case,
                        "margin": margin,
                        "method": method,
                        "outside_allowed_changed_pixels": outside,
                        "added_editable_pixels": int(np.count_nonzero(mask & ~original_pixels)),
                        "changed_pixels_in_added_ring": int(
                            np.count_nonzero(changed & ~original_pixels)
                        ),
                        "mask_sha256": feather.sha256(output / f"allowed-{margin}px.png"),
                        "sha256": feather.sha256(folder / f"{name}.png"),
                    }
                )
    feather.write_json(
        output / "report.json",
        {
            "settings": plan,
            "results": rows,
            "seconds": time.monotonic() - started,
            "packages": {"numpy": np.__version__, "pillow": pillow_version},
            "warning": "Added rings are intentionally editable. Exact preservation applies outside the displayed EXPANDED boundary, not outside the original selection.",
        },
    )
    gallery(plan, output, rows)


def gallery(plan, output, rows):
    parts = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Explicit expanded edit areas</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}a{color:#9cf}.scroll{overflow:auto}table{border-collapse:collapse}td,th{border:1px solid #444;padding:8px;vertical-align:top}img{width:300px}p{max-width:90ch}</style>',
        "<h1>Explicit expanded edit areas</h1><p><strong>The added margin is editable here.</strong> Yellow marks the final editable boundary; cyan marks the original boundary where distinct. Pink shading shows newly editable pixels. Every final image preserves pixels outside its yellow boundary exactly. Original inputs are unchanged.</p>",
        "<p>Saved predictions only, no new generation. Compare cap completeness, seams, background changes, colour and ghosting. Colour correction can tint foreground near the boundary.</p>",
        f'<p>{html.escape(plan["prompt"])}</p><div class="scroll"><table><tr><th>Boundary preview</th>',
    ]
    parts.extend(f"<th>{m}px margin</th>" for m in plan["margins"])
    parts.append("</tr><tr><th>Allowed edit area</th>")
    parts.extend(
        f'<td><a href="boundary-{m}px.png"><img src="boundary-{m}px.png"></a><br><a href="allowed-{m}px.png">Binary mask</a></td>'
        for m in plan["margins"]
    )
    parts.append("</tr></table></div>")
    for case in plan["cases"]:
        parts.append(f"<h2>{html.escape(case)}</h2>")
        for closeup in (False, True):
            parts.append(
                "<h3>"
                + ("Close-ups" if closeup else "Full images")
                + '</h3><div class="scroll"><table><tr><th>Method</th>'
            )
            parts.extend(f"<th>{m}px margin</th>" for m in plan["margins"])
            parts.append("</tr>")
            for method in ("hard", "feather2", "local-feather2"):
                parts.append(f"<tr><th>{method}</th>")
                for margin in plan["margins"]:
                    path = f"{case}/margin{margin}-{method}" + ("-crop" if closeup else "") + ".png"
                    parts.append(f'<td><a href="{path}"><img src="{path}" loading="lazy"></a></td>')
                parts.append("</tr>")
            parts.append("</table></div>")
    (output / "index.html").write_text("".join(parts))
    if not (output / "review.csv").exists():
        (output / "review.csv").write_text(
            "case,margin,method,cap_0_5,seam_0_5,colour_0_5,ghosting_0_5,overall_0_5,notes\n"
            + "".join(f"{r['case']},{r['margin']},{r['method']},,,,,,\n" for r in rows)
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--margins", type=int, nargs="+", default=[0, 8, 16])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        plan = make_plan(args.run or latest_run(), args.margins)
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("PIL") is None:
            python = feather.cpu_python()
            if args.worker or python is None:
                raise ValueError("Run with existing project Python containing NumPy/Pillow.")
            raise SystemExit(
                subprocess.run(
                    [str(python), "-I", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                    check=False,
                ).returncode
            )
        run = Path(plan["run"])
        output = (
            (args.output or run / ("paste-margin-" + time.strftime("%Y%m%d-%H%M%S")))
            .expanduser()
            .resolve()
        )
        if run.is_relative_to(output):
            raise ValueError("Output must be separate from the source run and its parents.")
        manifest = output / "comparison.json"
        if (
            output.exists()
            and any(output.iterdir())
            and (not manifest.is_file() or json.loads(manifest.read_text()) != plan)
        ):
            raise ValueError("Output occupied or settings changed; choose a new folder.")
        output.mkdir(parents=True, exist_ok=True)
        feather.write_json(manifest, plan)
        process(plan, output)
        print(f"Gallery: {output / 'index.html'}")
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

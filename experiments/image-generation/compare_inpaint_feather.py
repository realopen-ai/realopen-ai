"""CPU-only inward feather comparison using completed ControlNet predictions.

No generation, GPU, downloads or model changes. Default widths: 0, 2, 4, 8, 16
working-resolution pixels. Width zero is the exact hard-mask baseline. Feather
weights stay zero outside the mask; the protected source pixels never change.
"""

import argparse
import hashlib
import html
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(4 * 1024**2):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(".part")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def latest_run():
    folder = PROJECT / "data/model-tests/z-image-controlnet-inpaint/results"
    choices = [
        p
        for p in folder.glob("*")
        if (p / "experiment.json").is_file()
        and (p / "source.png").is_file()
        and (p / "mask.png").is_file()
    ]
    if not choices:
        raise ValueError("No ControlNet experiment found. Supply --run /path/to/completed/run.")
    return max(choices, key=lambda p: (p / "experiment.json").stat().st_mtime_ns)


def make_plan(run, cases, widths):
    run = run.expanduser().resolve()
    settings = json.loads((run / "experiment.json").read_text())
    available = []
    for job in settings.get("jobs", []):
        ident = job.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", ident):
            raise ValueError("Invalid case ID in experiment settings.")
        folder = (run / ident).resolve()
        if not folder.is_relative_to(run):
            raise ValueError("Case folder leaves the experiment directory.")
        if (
            job.get("method") == "controlnet"
            and (folder / "raw.png").is_file()
            and (folder / "report.json").is_file()
        ):
            available.append(ident)
    selected = cases or available
    if not selected or any(ident not in available for ident in selected):
        raise ValueError("Select completed ControlNet cases containing raw.png and report.json.")
    if len(set(selected)) != len(selected):
        raise ValueError("Select each case once.")
    if (
        not widths
        or len(set(widths)) != len(widths)
        or any(type(w) is not int or not 0 <= w <= 128 for w in widths)
    ):
        raise ValueError("Choose unique integer feather widths from 0 to 128 pixels.")
    widths = sorted({0, *widths})
    return {
        "version": 1,
        "run": str(run),
        "cases": selected,
        "widths": widths,
        "source_sha256": sha256(run / "source.png"),
        "mask_sha256": sha256(run / "mask.png"),
        "raw_sha256": {ident: sha256(run / ident / "raw.png") for ident in selected},
        "experiment_sha256": sha256(run / "experiment.json"),
        "script_sha256": sha256(Path(__file__)),
        "method": "Euclidean distance to black mask pixels; smoothstep(max(distance-1,0)/width), clamped inside mask. No Gaussian blur or edits outside mask.",
        "prompt": settings.get("prompt", ""),
    }


def squared_distance_1d(values):
    """Lower envelope of squared parabolas, in O(n), without a SciPy dependency."""
    import numpy as np

    n = len(values)
    vertices = np.empty(n, dtype=np.int64)
    bounds = np.empty(n + 1, dtype=np.float64)
    vertices[0] = 0
    bounds[0] = -np.inf
    bounds[1] = np.inf
    last = 0
    for q in range(1, n):
        while True:
            v = vertices[last]
            crossing = ((values[q] + q * q) - (values[v] + v * v)) / (2 * (q - v))
            if crossing > bounds[last]:
                break
            last -= 1
        last += 1
        vertices[last] = q
        bounds[last] = crossing
        bounds[last + 1] = np.inf
    result = np.empty(n, dtype=np.float64)
    last = 0
    for q in range(n):
        while bounds[last + 1] < q:
            last += 1
        result[q] = (q - vertices[last]) ** 2 + values[vertices[last]]
    return result


def inward_distance(mask):
    import numpy as np

    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or not mask.size:
        raise ValueError("Use a nonempty two-dimensional mask.")
    if mask.all():
        return np.full(mask.shape, np.inf)
    h, w = mask.shape
    distances = np.where(mask, float((h + w + 1) ** 2), 0.0)
    for y in range(h):
        distances[y, :] = squared_distance_1d(distances[y, :])
    for x in range(w):
        distances[:, x] = squared_distance_1d(distances[:, x])
    return np.sqrt(distances)


def inward_alpha(mask, distance, width):
    import numpy as np

    mask = np.asarray(mask, dtype=bool)
    if width == 0:
        return mask.astype(np.uint8) * 255
    t = np.clip((distance - 1.0) / width, 0, 1)
    alpha = np.rint((t * t * (3 - 2 * t)) * 255).astype(np.uint8)
    alpha[~mask] = 0
    return alpha


def process(plan, output):
    import numpy as np
    from PIL import Image
    from PIL import __version__ as pillow_version

    run = Path(plan["run"])
    started = time.monotonic()
    with Image.open(run / "source.png") as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("Source exceeds 16 megapixels.")
        source = image.convert("RGB")
    with Image.open(run / "mask.png") as image:
        if image.size != source.size:
            raise ValueError("Mask and source dimensions differ.")
        mask_image = image.convert("L").point(lambda x: 255 if x >= 128 else 0)
    if mask_image.getbbox() is None:
        raise ValueError("The saved mask has no editable pixels.")
    # Validate all predictions before making comparison files.
    raw_images = {}
    for ident in plan["cases"]:
        with Image.open(run / ident / "raw.png") as image:
            if image.size != source.size:
                raise ValueError(f"Raw prediction dimensions differ: {ident}")
            raw_images[ident] = image.convert("RGB")
    source_pixels = np.array(source)
    mask = np.array(mask_image) >= 128
    distance = inward_distance(mask)
    distance_seconds = time.monotonic() - started
    bbox = mask_image.getbbox()
    margin = max(plan["widths"]) + 8
    crop = (
        max(0, bbox[0] - margin),
        max(0, bbox[1] - margin),
        min(source.width, bbox[2] + margin),
        min(source.height, bbox[3] + margin),
    )
    output.mkdir(parents=True, exist_ok=True)
    source.save(output / "source.png")
    mask_image.save(output / "mask.png")
    rows = []
    for width in plan["widths"]:
        alpha = inward_alpha(mask, distance, width)
        if np.any(alpha[~mask]):
            raise RuntimeError("Feathering leaked outside the mask.")
        alpha_image = Image.fromarray(alpha)
        alpha_image.save(output / f"alpha-{width}px.png")
        for ident, raw in raw_images.items():
            folder = output / ident
            folder.mkdir(exist_ok=True)
            result = Image.composite(raw, source, alpha_image)
            pixels = np.array(result)
            changed = np.any(pixels != source_pixels, axis=2)
            outside_changes = int(np.count_nonzero(changed & ~mask))
            if outside_changes:
                raise RuntimeError("Protected source pixels changed.")
            filename = f"feather-{width}px.png"
            result.save(folder / filename)
            result.crop(crop).save(folder / f"crop-{width}px.png")
            row = {
                "case": ident,
                "width_pixels": width,
                "outside_changed_pixels": outside_changes,
                "partial_alpha_pixels": int(np.count_nonzero((alpha > 0) & (alpha < 255))),
                "source_reintroduced_mask_pixels": int(np.count_nonzero(mask & (alpha < 255))),
                "image_sha256": sha256(folder / filename),
            }
            rows.append(row)
            print(f"{ident}, {width}px: protected pixels unchanged", flush=True)
    report = {
        "settings": plan,
        "image_size": list(source.size),
        "distance_and_input_seconds": distance_seconds,
        "total_seconds": time.monotonic() - started,
        "results": rows,
        "packages": {"numpy": np.__version__, "pillow": pillow_version},
        "interpretation": "Feathering can hide a hard seam but can also bring the original object back near the mask edge. It cannot regenerate missing parts or correct a poorly fitted replacement.",
    }
    write_json(output / "report.json", report)
    gallery(output, plan, rows)


def gallery(output, plan, rows):
    widths = plan["widths"]
    head = (
        "<tr><th>Prediction</th>"
        + "".join(
            f"<th>{w}px" + (" — hard edge" if w == 0 else " inward") + "</th>" for w in widths
        )
        + "</tr>"
    )
    tables = []
    for closeup in (False, True):
        body = []
        for ident in plan["cases"]:
            cells = []
            for width in widths:
                image = f"{ident}/" + (
                    f"crop-{width}px.png" if closeup else f"feather-{width}px.png"
                )
                cells.append(
                    f'<td><a href="{image}"><img loading="lazy" src="{image}" alt="{html.escape(ident)} {width}px"></a></td>'
                )
            body.append("<tr><th>" + html.escape(ident) + "</th>" + "".join(cells) + "</tr>")
        tables.append('<div class="scroll"><table>' + head + "".join(body) + "</table></div>")
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Inward mask feather comparison</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}a{color:#9cf}.inputs{display:flex;gap:16px}.inputs img{width:220px;max-width:40vw}.scroll{overflow-x:auto}table{border-collapse:collapse}td,th{padding:8px;vertical-align:top;border:1px solid #444}td img{width:280px;max-width:none}th{max-width:150px}p{max-width:90ch}</style><h1>Inward feather comparison</h1><p>Same raw predictions, no new inference. All unpainted pixels remain exact. Inspect the boundary halo and whether the original object returns along the edge. Feathering cannot fix incomplete replacement geometry.</p><p>'
        + html.escape(plan.get("prompt", ""))
        + '</p><div class="inputs"><div>Source<br><img src="source.png"></div><div>White = editable<br><img src="mask.png"></div></div><h2>Full images</h2>'
        + tables[0]
        + "<h2>Mask-region close-ups</h2>"
        + tables[1]
        + "<p>Alpha maps: "
        + ", ".join(f'<a href="alpha-{w}px.png">{w}px</a>' for w in widths)
        + "</p><p>Record visual judgments in review.csv; report.json records exact preservation checks and hashes.</p>"
    )
    review = output / "review.csv"
    if not review.exists():
        review.write_text(
            "case,width_pixels,seam_0_5,old_object_ghosting_0_5,overall_0_5,notes\n"
            + "".join(f"{row['case']},{row['width_pixels']},,,,\n" for row in rows)
        )


def cpu_python():
    choices = list((PROJECT / "data/image-generation").glob("*/apple/mlx/bin/python")) + list(
        (PROJECT / "data/native/envs").glob("*/backend/bin/python")
    )
    return next((p for p in choices if p.is_file()), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", type=Path, help="Completed ControlNet experiment directory; default: latest."
    )
    parser.add_argument(
        "--cases", nargs="+", help="Completed case IDs; default: all ControlNet cases."
    )
    parser.add_argument(
        "--widths",
        nargs="+",
        type=int,
        default=[0, 2, 4, 8, 16],
        help="Inward feather widths in working-resolution pixels. Zero is always included.",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        plan = make_plan(args.run or latest_run(), args.cases, args.widths)
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if importlib.util.find_spec("PIL") is None or importlib.util.find_spec("numpy") is None:
            python = cpu_python()
            if args.worker or python is None:
                raise ValueError(
                    "Pillow and NumPy are required. Run with an existing project's MLX or backend Python; no model is loaded."
                )
            completed = subprocess.run(
                [str(python), "-I", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                check=False,
            )
            raise SystemExit(completed.returncode)
        run = Path(plan["run"])
        output = (
            (args.output or run / ("feather-" + time.strftime("%Y%m%d-%H%M%S")))
            .expanduser()
            .resolve()
        )
        if run.is_relative_to(output):
            raise ValueError("Choose a separate output folder, not the source run or its parent.")
        if (output / "comparison.json").exists() and json.loads(
            (output / "comparison.json").read_text()
        ) != plan:
            raise ValueError(
                "Output settings/inputs/code differ. Choose another --output directory."
            )
        # No source files are overwritten; reject unrelated existing folders.
        if output.exists() and any(output.iterdir()) and not (output / "comparison.json").is_file():
            raise ValueError(
                "Output is not an existing feather comparison. Choose an empty folder."
            )
        output.mkdir(parents=True, exist_ok=True)
        write_json(output / "comparison.json", plan)
        process(plan, output)
        print(f"Gallery: {output / 'index.html'}\nReport: {output / 'report.json'}", flush=True)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

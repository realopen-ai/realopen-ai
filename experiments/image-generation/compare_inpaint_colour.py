"""Compare boundary colour correction on saved inpainting predictions, CPU only."""

import argparse
import html
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("feather", HERE / "compare_inpaint_feather.py")
feather = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feather)


def correction_field(source, raw, mask, ring_width=16, sigma=24):
    """Estimate source-minus-prediction colour bias using only protected pixels."""
    import numpy as np

    outside_distance = feather.inward_distance(~mask)
    ring = (~mask) & (outside_distance <= ring_width)
    if np.count_nonzero(ring) < 16:
        raise ValueError("Not enough unpainted pixels around the mask to estimate colour.")
    residual = source.astype(float) - raw.astype(float)
    offset = np.median(residual[ring], axis=0)
    # Robustly limit contributions from changed texture, object edges and outliers.
    residual = np.clip(residual, offset - 32, offset + 32)

    radius = int(3 * sigma)
    positions = np.arange(-radius, radius + 1, dtype=float)
    kernel = np.exp(-0.5 * (positions / sigma) ** 2)
    kernel /= kernel.sum()

    def blur(values):
        padded = np.pad(values, ((0, 0), (radius, radius)))
        horizontal = np.apply_along_axis(
            lambda row: np.convolve(row, kernel, mode="valid"), 1, padded
        )
        padded = np.pad(horizontal, ((radius, radius), (0, 0)))
        return np.apply_along_axis(lambda col: np.convolve(col, kernel, mode="valid"), 0, padded)

    weight = blur(ring.astype(float))
    local = np.empty_like(residual)
    for channel in range(3):
        numerator = blur(residual[:, :, channel] * ring)
        estimate = numerator / np.maximum(weight, 1e-8)
        local[:, :, channel] = np.where(weight >= 0.01, estimate, offset[channel])
    local = np.clip(local, offset - 32, offset + 32)
    return offset, local, ring


def corrected_prediction(raw, field, mask, distance, band=32):
    import numpy as np

    # Corrections fade inward; the deep object interior retains raw prediction.
    t = np.clip((distance - 1) / band, 0, 1)
    taper = (1 - t * t * (3 - 2 * t)) * mask
    corrected = np.rint(raw.astype(float) + field * taper[:, :, None])
    return corrected.clip(0, 255).astype(np.uint8)


def process(plan, output):
    import numpy as np
    from PIL import Image
    from PIL import __version__ as pillow_version

    started = time.monotonic()
    run = Path(plan["run"])
    with Image.open(run / "source.png") as im:
        if im.width * im.height > 16_000_000:
            raise ValueError("Source exceeds 16 megapixels.")
        source = np.array(im.convert("RGB"))
    with Image.open(run / "mask.png") as im:
        mask = np.array(im.convert("L")) >= 128
    if mask.shape != source.shape[:2] or not mask.any():
        raise ValueError("Mask must match the source and contain painted pixels.")
    distance = feather.inward_distance(mask)
    predictions = {}
    for case in plan["cases"]:
        with Image.open(run / case / "raw.png") as im:
            predictions[case] = np.array(im.convert("RGB"))
        if predictions[case].shape != source.shape:
            raise ValueError(f"Prediction dimensions differ: {case}")
    output.mkdir(parents=True, exist_ok=True)
    Image.fromarray(source).save(output / "source.png")
    mask_image = Image.fromarray(mask.astype(np.uint8) * 255)
    mask_image.save(output / "mask.png")
    bbox = mask_image.getbbox()
    crop = (
        max(0, bbox[0] - 24),
        max(0, bbox[1] - 24),
        min(source.shape[1], bbox[2] + 24),
        min(source.shape[0], bbox[3] + 24),
    )
    rows = []
    estimates = {}
    for case, raw in predictions.items():
        offset, local, ring = correction_field(source, raw, mask, plan["ring"], plan["sigma"])
        estimates[case] = {"median_rgb_offset": offset.tolist(), "sample_pixels": int(ring.sum())}
        Image.fromarray(ring.astype(np.uint8) * 255).save(output / f"{case}-sample-ring.png")
        folder = output / case
        folder.mkdir(exist_ok=True)
        for method, field in (("baseline", None), ("offset", offset), ("local", local)):
            corrected = (
                raw
                if field is None
                else corrected_prediction(raw, field, mask, distance, plan["band"])
            )
            for width in plan["widths"]:
                alpha = feather.inward_alpha(mask, distance, width)
                result = Image.composite(
                    Image.fromarray(corrected), Image.fromarray(source), Image.fromarray(alpha)
                )
                pixels = np.array(result)
                outside_changes = int(np.any(pixels != source, axis=2)[~mask].sum())
                if outside_changes:
                    raise RuntimeError("Protected pixels changed.")
                name = f"{method}-{width}px"
                result.save(folder / f"{name}.png")
                result.crop(crop).save(folder / f"{name}-crop.png")
                rows.append(
                    {
                        "case": case,
                        "method": method,
                        "width": width,
                        "outside_changed_pixels": outside_changes,
                        "sha256": feather.sha256(folder / f"{name}.png"),
                    }
                )
        print(f"Compared {case}: protected pixels unchanged", flush=True)
    feather.write_json(
        output / "report.json",
        {
            "settings": plan,
            "estimates": estimates,
            "results": rows,
            "seconds": time.monotonic() - started,
            "packages": {"numpy": np.__version__, "pillow": pillow_version},
        },
    )
    gallery(output, plan, rows)


def gallery(output, plan, rows):
    content = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
        "<title>Inpainting colour comparison</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}a{color:#9cf}table{border-collapse:collapse}td,th{border:1px solid #444;padding:8px}td img{width:280px}.scroll{overflow:auto}p{max-width:90ch}</style>",
        "<h1>Boundary colour matching</h1><p>Same saved predictions. Baseline versus median RGB offset versus locally smoothed RGB correction. Estimates use only an unpainted exterior ring; corrections fade to zero inside the painted area. All unpainted pixels remain exact.</p>",
        "<p>This is colour correction, not background segmentation. It may tint foreground near the mask edge; inspect bottle colour, halos and old-object ghosting. A smoother seam alone is not a quality pass.</p>",
        f'<p>{html.escape(plan["prompt"])}</p><a href="source.png">Source</a> · <a href="mask.png">Mask</a>',
    ]
    for case in plan["cases"]:
        content.append(
            f'<h2>{html.escape(case)}</h2><a href="{case}-sample-ring.png">Colour sampling ring</a>'
        )
        for closeup in (False, True):
            content.append(
                "<h3>"
                + ("Close-ups" if closeup else "Full images")
                + '</h3><div class="scroll"><table><tr><th>Method</th>'
            )
            content.extend(f"<th>{w}px feather</th>" for w in plan["widths"])
            content.append("</tr>")
            for method in ("baseline", "offset", "local"):
                content.append(f"<tr><th>{method}</th>")
                for width in plan["widths"]:
                    name = f"{case}/{method}-{width}px" + ("-crop" if closeup else "") + ".png"
                    content.append(
                        f'<td><a href="{name}"><img src="{name}" loading="lazy"></a></td>'
                    )
                content.append("</tr>")
            content.append("</table></div>")
    (output / "index.html").write_text("".join(content))
    if not (output / "review.csv").exists():
        (output / "review.csv").write_text(
            "case,method,width,seam_0_5,colour_fidelity_0_5,ghosting_0_5,overall_0_5,notes\n"
            + "".join(f"{r['case']},{r['method']},{r['width']},,,,,\n" for r in rows)
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        plan = feather.make_plan(args.run or feather.latest_run(), args.cases, [0, 2, 4])
        plan.update(
            method="Exterior-ring RGB residual correction, median or normalized Gaussian local estimate; smoothstep inward taper and optional inward feather. Protected pixels remain exact.",
            experiment="boundary-colour",
            ring=16,
            sigma=24,
            band=32,
            colour_script_sha256=feather.sha256(Path(__file__)),
        )
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("PIL") is None:
            python = feather.cpu_python()
            if args.worker or python is None:
                raise ValueError("Run with an existing project Python containing NumPy and Pillow.")
            raise SystemExit(
                subprocess.run(
                    [str(python), "-I", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                    check=False,
                ).returncode
            )
        run = Path(plan["run"])
        output = (
            (args.output or run / ("colour-" + time.strftime("%Y%m%d-%H%M%S")))
            .expanduser()
            .resolve()
        )
        if run.is_relative_to(output):
            raise ValueError("Output must be separate from the original run and its parents.")
        manifest = output / "comparison.json"
        if (
            output.exists()
            and any(output.iterdir())
            and (not manifest.is_file() or json.loads(manifest.read_text()) != plan)
        ):
            raise ValueError("Output is occupied or settings differ; choose a new folder.")
        output.mkdir(parents=True, exist_ok=True)
        feather.write_json(manifest, plan)
        process(plan, output)
        print(f"Gallery: {output / 'index.html'}")
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

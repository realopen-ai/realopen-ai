"""CPU-only normal Poisson blend versus saved-image compositing baselines.

Uses NumPy/Pillow already installed; no OpenCV, SciPy, models or downloads.
Solves for harmonic RGB corrections inside the explicitly expanded edit mask.
"""

import argparse
import html
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("poisson_margin", HERE / "compare_inpaint_margin.py")
margin_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(margin_tool)
feather = margin_tool.feather
colour = margin_tool.colour


def dst(values, axis):
    """Unnormalised DST-I through an odd FFT extension (no SciPy)."""
    import numpy as np

    n = values.shape[axis]
    shape = list(values.shape)
    shape[axis] = 2 * (n + 1)
    odd = np.zeros(shape, dtype=float)
    selection = [slice(None)] * values.ndim
    selection[axis] = slice(1, n + 1)
    odd[tuple(selection)] = values
    selection[axis] = slice(n + 2, None)
    odd[tuple(selection)] = -np.flip(values, axis=axis)
    spectrum = np.fft.fft(odd, axis=axis)
    selection[axis] = slice(1, n + 1)
    return -spectrum.imag[tuple(selection)] / 2


def rectangle_inverse(values, eigenvalues):
    h, w = values.shape[:2]
    transformed = dst(dst(values, 0), 1) / eigenvalues[:, :, None]
    return dst(dst(transformed, 0), 1) * (4 / ((h + 1) * (w + 1)))


def laplacian(values, mask):
    result = 4 * values.copy()
    result[1:] -= values[:-1]
    result[:-1] -= values[1:]
    result[:, 1:] -= values[:, :-1]
    result[:, :-1] -= values[:, 1:]
    result[~mask] = 0
    return result


def poisson_blend(source, prediction, mask, tolerance=1e-6, max_iterations=1000):
    """Normal source-gradient cloning with destination Dirichlet boundary values.

    Solve A*c = boundary(destination - prediction), then output prediction+c inside
    mask. No destination gradients are mixed in; old-object gradients aren't reused.
    Float results are clipped/rounded only after convergence. Outside pixels copied.
    """
    import numpy as np

    source = np.asarray(source)
    prediction = np.asarray(prediction)
    mask = np.asarray(mask, dtype=bool)
    if (
        source.shape != prediction.shape
        or source.ndim != 3
        or source.shape[2] != 3
        or mask.shape != source.shape[:2]
    ):
        raise ValueError("Use matching RGB arrays and a matching 2D mask.")
    if not np.isfinite(source).all() or not np.isfinite(prediction).all() or not mask.any():
        raise ValueError("Use finite images and a nonempty edit mask.")
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        raise ValueError("This experiment requires one protected pixel around the image border.")
    if tolerance <= 0 or max_iterations < 1:
        raise ValueError("Invalid solver tolerance or iteration limit.")
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    # One exterior pixel around the solve domain supplies exact boundary values.
    region = (slice(y0 - 1, y1 + 1), slice(x0 - 1, x1 + 1))
    selected = mask[region]
    difference = source[region].astype(float) - prediction[region].astype(float)
    boundary = np.where(selected[:, :, None], 0, difference)
    b = -laplacian(boundary, selected)
    h, w = selected.shape
    eigenvalues = (
        4
        - 2 * np.cos(np.pi * np.arange(1, h + 1) / (h + 1))[:, None]
        - 2 * np.cos(np.pi * np.arange(1, w + 1) / (w + 1))[None, :]
    )

    def precondition(values):
        result = rectangle_inverse(values, eigenvalues)
        result[~selected] = 0
        return result

    correction = np.zeros_like(b)
    residual = b.copy()
    norm = np.sqrt(np.sum(b * b, axis=(0, 1)))
    z = precondition(residual)
    direction = z.copy()
    rz = np.sum(residual * z, axis=(0, 1))
    iterations = 0
    relative = np.zeros(3)
    for iterations in range(max_iterations + 1):
        residual_norm = np.sqrt(np.sum(residual * residual, axis=(0, 1)))
        relative = residual_norm / np.maximum(norm, 1e-30)
        active = residual_norm > tolerance * np.maximum(norm, 1e-12)
        if not active.any():
            break
        if iterations == max_iterations:
            raise RuntimeError(f"Poisson solver did not converge: {relative.tolist()}")
        direction[:, :, ~active] = 0
        applied = laplacian(direction, selected)
        denom = np.sum(direction * applied, axis=(0, 1))
        if np.any(denom[active] <= 0):
            raise RuntimeError("Poisson solver lost positive definiteness.")
        alpha = np.zeros(3)
        np.divide(rz, denom, out=alpha, where=active)
        correction += direction * alpha
        residual -= applied * alpha
        z = precondition(residual)
        next_rz = np.sum(residual * z, axis=(0, 1))
        beta = np.zeros(3)
        np.divide(next_rz, rz, out=beta, where=active & (rz != 0))
        direction = z + direction * beta
        rz = next_rz
    # Recompute the true residual rather than relying only on CG recurrences.
    true_residual = b - laplacian(correction, selected)
    true_relative = np.sqrt(np.sum(true_residual**2, axis=(0, 1))) / np.maximum(norm, 1e-12)
    if np.any(true_relative > tolerance * 2):
        raise RuntimeError(f"Poisson residual check failed: {true_relative.tolist()}")
    floats = prediction[region].astype(float) + correction
    result = source.copy()
    patch = result[region].copy()
    patch[selected] = np.rint(floats[selected]).clip(0, 255).astype(np.uint8)
    result[region] = patch
    return result, {
        "iterations": iterations,
        "relative_residual_rgb": true_relative.tolist(),
        "clipped_channel_values": int(
            np.count_nonzero((floats[selected] < 0) | (floats[selected] > 255))
        ),
        "mean_absolute_rgb_correction": np.mean(np.abs(correction[selected]), axis=0).tolist(),
        "tolerance": tolerance,
        "domain_pixels": int(selected.sum()),
    }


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
        original = im.convert("L").point(lambda p: 255 if p >= 128 else 0)
    allowed = margin_tool.expanded_mask(original, plan["margin"])
    mask = np.array(allowed) >= 128
    source_pixels = np.array(source)
    distance = feather.inward_distance(mask)
    output.mkdir(parents=True, exist_ok=True)
    source.save(output / "source.png")
    allowed.save(output / "allowed-mask.png")
    margin_tool.overlay(source, original, allowed).save(output / "boundary.png")
    rows = []
    bbox = allowed.getbbox()
    crop = (
        max(0, bbox[0] - 24),
        max(0, bbox[1] - 24),
        min(source.width, bbox[2] + 24),
        min(source.height, bbox[3] + 24),
    )
    for case in plan["cases"]:
        with Image.open(run / case / "mapped-raw.png") as im:
            if im.size != source.size:
                raise ValueError("Prediction dimensions differ.")
            raw = im.convert("RGB")
        with Image.open(run / case / "generation-mask-original.png") as im:
            if im.size != source.size or np.any(mask & ~(np.array(im.convert("L")) >= 128)):
                raise ValueError("Paste mask exceeds saved generation mask.")
        pixels = np.array(raw)
        _, field, _ = colour.correction_field(source_pixels, pixels, mask)
        corrected = colour.corrected_prediction(pixels, field, mask, distance)
        alpha = Image.fromarray(feather.inward_alpha(mask, distance, 2))
        poisson_started = time.monotonic()
        poisson, solver = poisson_blend(source_pixels, pixels, mask)
        solver["seconds"] = time.monotonic() - poisson_started
        folder = output / case
        folder.mkdir(exist_ok=True)
        raw.save(folder / "raw.png")
        for name, result in (
            ("hard", Image.composite(raw, source, allowed)),
            ("local-feather2", Image.composite(Image.fromarray(corrected), source, alpha)),
            ("poisson-normal", Image.fromarray(poisson)),
        ):
            final = np.array(result)
            outside = int(np.count_nonzero(np.any(final != source_pixels, axis=2) & ~mask))
            if outside:
                raise RuntimeError("Protected pixels changed.")
            result.save(folder / f"{name}.png")
            result.crop(crop).save(folder / f"{name}-crop.png")
            rows.append(
                {
                    "case": case,
                    "method": name,
                    "outside_allowed_changed_pixels": outside,
                    "sha256": feather.sha256(folder / f"{name}.png"),
                    "solver": solver if name == "poisson-normal" else None,
                }
            )
        print(
            f"{case}: solver converged in {solver['iterations']} iterations; protected pixels unchanged.",
            flush=True,
        )
    feather.write_json(
        output / "report.json",
        {
            "settings": plan,
            "results": rows,
            "seconds": time.monotonic() - started,
            "packages": {"numpy": np.__version__, "pillow": pillow_version},
            "method": "NumPy PCG normal Poisson cloning, discrete 4-neighbour Laplacian with destination Dirichlet boundary; FFT rectangle inverse preconditioner. Not OpenCV and not mixed cloning. RGB solved in byte/sRGB coordinates, not linear light.",
        },
    )
    parts = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Normal Poisson comparison</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}a{color:#9cf}.grid{display:flex;overflow:auto;gap:16px}img{width:420px}p{max-width:90ch}</style><h1>Normal Poisson blending</h1>',
        f'<p>{html.escape(plan["prompt"])}</p><p>Yellow is the expanded editable boundary; pink is the added editable ring. Pixels outside yellow remain exact. Compare seam removal against bottle colour drift, especially the red label and dark cola. Same saved prediction; no inference.</p><a href="boundary.png"><img src="boundary.png"></a>',
    ]
    for case in plan["cases"]:
        parts.append(f'<h2>{html.escape(case)}</h2><a href="{case}/raw.png">Raw prediction</a>')
        for closeup in (False, True):
            parts.append(
                "<h3>" + ("Close-ups" if closeup else "Full images") + '</h3><div class="grid">'
            )
            for method in ("hard", "local-feather2", "poisson-normal"):
                path = f"{case}/{method}" + ("-crop" if closeup else "") + ".png"
                parts.append(f'<div><h4>{method}</h4><a href="{path}"><img src="{path}"></a></div>')
            parts.append("</div>")
    (output / "index.html").write_text("".join(parts))
    if not (output / "review.csv").exists():
        (output / "review.csv").write_text(
            "case,method,seam_0_5,label_colour_0_5,cola_colour_0_5,overall_0_5,notes\n"
            + "".join(f"{r['case']},{r['method']},,,,,\n" for r in rows)
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--margin", type=int, default=24)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        plan = margin_tool.make_plan(args.run or margin_tool.latest_run(), [args.margin])
        plan.update(
            method="Normal source-gradient Poisson blending versus hard paste and local colour correction; exact preservation outside the expanded mask.",
            margins=[args.margin],
            experiment="normal-poisson",
            margin=args.margin,
            poisson_script_sha256=feather.sha256(Path(__file__)),
            margin_script_sha256=feather.sha256(HERE / "compare_inpaint_margin.py"),
        )
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("PIL") is None:
            python = feather.cpu_python()
            if args.worker or python is None:
                raise ValueError("Use existing project Python with NumPy/Pillow.")
            raise SystemExit(
                subprocess.run(
                    [str(python), "-I", str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                    check=False,
                ).returncode
            )
        run = Path(plan["run"])
        output = (
            (args.output or run / ("poisson-" + time.strftime("%Y%m%d-%H%M%S")))
            .expanduser()
            .resolve()
        )
        if run.is_relative_to(output):
            raise ValueError("Choose an output separate from the input run and its parents.")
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
        print(f"Gallery: {output / 'index.html'}", flush=True)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

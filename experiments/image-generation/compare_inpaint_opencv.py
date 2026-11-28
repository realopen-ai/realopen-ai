"""Compare actual OpenCV NORMAL_CLONE/MIXED_CLONE with NumPy normal Poisson.

CPU only, saved predictions. Requires isolated opencv-python-headless==4.12.0.88,
NumPy==2.2.6 and Pillow==11.2.1. No model downloads or inference.
"""

import argparse
import html
import importlib.util
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("opencv_poisson", HERE / "compare_inpaint_poisson.py")
poisson = importlib.util.module_from_spec(spec)
spec.loader.exec_module(poisson)
margin_tool = poisson.margin_tool
feather = poisson.feather


def opencv_clone(source, prediction, mask, mode):
    import cv2
    import numpy as np

    source = np.asarray(source)
    prediction = np.asarray(prediction)
    mask = np.asarray(mask, dtype=bool)
    if (
        source.dtype != np.uint8
        or prediction.dtype != np.uint8
        or source.shape != prediction.shape
        or source.ndim != 3
        or source.shape[2] != 3
        or mask.shape != source.shape[:2]
        or not mask.any()
    ):
        raise ValueError("Use matching uint8 RGB arrays and a nonempty matching mask.")
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        raise ValueError("Keep one protected pixel around the canvas border for a fair comparison.")
    flags = {"normal": cv2.NORMAL_CLONE, "mixed": cv2.MIXED_CLONE}
    if mode not in flags:
        raise ValueError("Choose normal or mixed cloning.")
    binary = mask.astype(np.uint8) * 255
    x, y, w, h = cv2.boundingRect(binary)
    if w < 4 or h < 4:
        raise ValueError("Mask bounding box is too small for OpenCV cloning.")
    # NORMAL_CLONE places the mask bounding-box centre at p. Canvas centre would
    # translate asymmetric/off-centre masks. Keep original image coordinates.
    centre = (x + w // 2, y + h // 2)
    started = time.monotonic()
    unrestrained = cv2.cvtColor(
        cv2.seamlessClone(
            cv2.cvtColor(prediction, cv2.COLOR_RGB2BGR),
            cv2.cvtColor(source, cv2.COLOR_RGB2BGR),
            binary.copy(),
            centre,
            flags[mode],
        ),
        cv2.COLOR_BGR2RGB,
    )
    outside_changes = int(np.count_nonzero(np.any(unrestrained != source, axis=2) & ~mask))
    # OpenCV solves over a rectangle. Explicitly enforce our allowed edit region.
    final = source.copy()
    final[mask] = unrestrained[mask]
    return (
        final,
        unrestrained,
        {
            "flag": int(flags[mode]),
            "centre": list(centre),
            "mask_bbox_xywh": [x, y, w, h],
            "seconds": time.monotonic() - started,
            "unrestricted_outside_mask_changed_pixels": outside_changes,
            "outside_mask_changed_pixels_after_restore": int(
                np.count_nonzero(np.any(final != source, axis=2) & ~mask)
            ),
        },
    )


def process(plan, output):
    import cv2
    import numpy as np
    from PIL import Image
    from PIL import __version__ as pillow_version

    started = time.monotonic()
    # Recompute the three baselines using the same inputs and dependency versions.
    poisson.process(plan, output)
    report = json.loads((output / "report.json").read_text())
    with Image.open(output / "source.png") as im:
        source = np.array(im.convert("RGB"))
    with Image.open(output / "allowed-mask.png") as im:
        mask = np.array(im) >= 128
        bbox = im.getbbox()
    crop = (
        max(0, bbox[0] - 24),
        max(0, bbox[1] - 24),
        min(source.shape[1], bbox[2] + 24),
        min(source.shape[0], bbox[3] + 24),
    )
    for case in plan["cases"]:
        folder = output / case
        with Image.open(folder / "raw.png") as im:
            prediction = np.array(im.convert("RGB"))
        for mode in ("normal", "mixed"):
            name = f"opencv-{mode}"
            final, unrestricted, metrics = opencv_clone(source, prediction, mask, mode)
            if metrics["outside_mask_changed_pixels_after_restore"]:
                raise RuntimeError("Protected pixels changed.")
            Image.fromarray(unrestricted).save(folder / f"{name}-unrestricted.png")
            image = Image.fromarray(final)
            image.save(folder / f"{name}.png")
            image.crop(crop).save(folder / f"{name}-crop.png")
            report["results"].append(
                {
                    "case": case,
                    "method": name,
                    "outside_allowed_changed_pixels": 0,
                    "sha256": feather.sha256(folder / f"{name}.png"),
                    "opencv": metrics,
                }
            )
            print(
                f"{case}/{name}: {metrics['seconds']:.3f}s; outside pixels restored and verified.",
                flush=True,
            )
    report["baseline_seconds"] = report["seconds"]
    report["seconds"] = time.monotonic() - started
    report["packages"].update(opencv=cv2.__version__, numpy=np.__version__, pillow=pillow_version)
    report["method"] = (
        "Actual cv2.seamlessClone NORMAL_CLONE and MIXED_CLONE versus NumPy normal Poisson, hard paste and local colour correction. Same RGB input, masks, alignment and final outside restoration. Unrestricted OpenCV outputs retained for audit."
    )
    feather.write_json(output / "report.json", report)
    methods = ("hard", "local-feather2", "poisson-normal", "opencv-normal", "opencv-mixed")
    parts = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>OpenCV Poisson comparison</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}a{color:#9cf}.grid{display:flex;overflow:auto;gap:16px}img{width:380px}p{max-width:100ch}</style><h1>Actual OpenCV comparison</h1>',
        f'<p>{html.escape(plan["prompt"])}</p><p>Five methods on the same saved prediction and expanded allowed mask. OpenCV 4.12.0: normal and mixed cloning. Yellow marks the allowed boundary. Pixels outside it are restored to the original for ALL final outputs, including OpenCV. Unrestricted versions are audit images, not final outputs.</p><p>Compare seam, colour cast, red label, dark cola, object shape and old-object ghosting. Mixed cloning may retain destination structure; reduced seam alone is not a quality pass.</p><a href="boundary.png"><img src="boundary.png"></a>',
    ]
    for case in plan["cases"]:
        parts.append(f'<h2>{html.escape(case)}</h2><a href="{case}/raw.png">Raw prediction</a>')
        for closeup in (False, True):
            parts.append(
                "<h3>" + ("Close-ups" if closeup else "Full images") + '</h3><div class="grid">'
            )
            for method in methods:
                path = f"{case}/{method}" + ("-crop" if closeup else "") + ".png"
                parts.append(f'<div><h4>{method}</h4><a href="{path}"><img src="{path}"></a></div>')
            parts.append("</div>")
        parts.append(
            f'<p>Audit: <a href="{case}/opencv-normal-unrestricted.png">Normal before outside restoration</a> · <a href="{case}/opencv-mixed-unrestricted.png">Mixed before outside restoration</a></p>'
        )
    (output / "index.html").write_text("".join(parts))
    # poisson.process creates its own three-row review file; preserve it and keep
    # the complete five-method review in a separate file across reruns.
    review = output / "opencv-review.csv"
    if not review.exists():
        review.write_text(
            "case,method,seam_0_5,label_colour_0_5,cola_colour_0_5,ghosting_0_5,overall_0_5,notes\n"
            + "".join(f"{case},{method},,,,,,\n" for case in plan["cases"] for method in methods)
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--margin", type=int, default=24)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        plan = margin_tool.make_plan(args.run or margin_tool.latest_run(), [args.margin])
        plan.update(
            experiment="actual-opencv-poisson",
            margin=args.margin,
            margins=[args.margin],
            method="Actual OpenCV NORMAL_CLONE/MIXED_CLONE versus NumPy normal Poisson, hard paste and local correction. Restore all pixels outside expanded allowed mask.",
            comparison_code_sha256={
                name: feather.sha256(HERE / name)
                for name in (
                    "compare_inpaint_opencv.py",
                    "compare_inpaint_poisson.py",
                    "compare_inpaint_margin.py",
                )
            },
        )
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if any(importlib.util.find_spec(package) is None for package in ("cv2", "numpy", "PIL")):
            raise ValueError(
                "Use an isolated Python with opencv-python-headless==4.12.0.88 numpy==2.2.6 Pillow==11.2.1; see experiments/image-generation/README.md."
            )
        import cv2
        import numpy as np
        from PIL import __version__ as pillow_version

        plan["packages"] = {
            "opencv": cv2.__version__,
            "numpy": np.__version__,
            "pillow": pillow_version,
        }
        run = Path(plan["run"])
        output = (
            (args.output or run / ("opencv-" + time.strftime("%Y%m%d-%H%M%S")))
            .expanduser()
            .resolve()
        )
        if run.is_relative_to(output):
            raise ValueError("Choose a separate output, not the source run or its parents.")
        manifest = output / "comparison.json"
        if (
            output.exists()
            and any(output.iterdir())
            and (not manifest.is_file() or json.loads(manifest.read_text()) != plan)
        ):
            raise ValueError("Output occupied or inputs/code/packages differ; choose a new folder.")
        output.mkdir(parents=True, exist_ok=True)
        feather.write_json(manifest, plan)
        process(plan, output)
        print(f"Gallery: {output / 'index.html'}", flush=True)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

"""Compare crop/context and expanded generation masks using installed MLX assets.

Four fresh ControlNet runs, one shared prompt encoding, no downloads. Final
compositing always uses the original selection, never the expanded generation mask.
"""

import argparse
import html
import importlib.util
import json
import math
import shutil
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load("context_bench", "benchmark_inpainting.py")
feather = load("context_feather", "compare_inpaint_feather.py")
colour = load("context_colour", "compare_inpaint_colour.py")


def jobs(expand):
    return [
        {"id": f"{view}-expand{growth}", "crop": view == "crop", "expand": growth}
        for view in ("full", "crop")
        for growth in (0, expand)
    ]


def select_jobs(expand, cases=None):
    available = jobs(expand)
    if cases is None:
        return available
    if len(set(cases)) != len(cases) or not cases or set(cases) - {j["id"] for j in available}:
        raise ValueError(
            "Choose unique case IDs from full-expand0, full-expandN, crop-expand0, crop-expandN (N = --expand)."
        )
    return [j for j in available if j["id"] in cases]


def square_crop(bbox, image_size, context):
    """Square, integer crop fully containing the mask and requested available context."""
    width, height = image_size
    if width != height:
        raise ValueError("Use a square saved experiment source.")
    left, top, right, bottom = bbox
    side = min(width, max(right - left, bottom - top) + 2 * context)
    x = min(max(0, (left + right - side) // 2), width - side)
    y = min(max(0, (top + bottom - side) // 2), height - side)
    return x, y, x + side, y + side


def prepare(source_path, mask_path, output, settings):
    from PIL import Image, ImageFilter

    with Image.open(source_path) as image:
        if image.width * image.height > 16_000_000 or image.width != image.height:
            raise ValueError("Use a square saved source under 16 megapixels.")
        source = image.convert("RGB")
    with Image.open(mask_path) as image:
        if image.size != source.size:
            raise ValueError("Source and mask dimensions differ.")
        mask = image.convert("L").point(lambda x: 255 if x >= 128 else 0)
    if mask.getbbox() is None or mask.getextrema() == (255, 255):
        raise ValueError("Use a selection with both painted and protected pixels.")
    # A common crop for both cropped cases isolates mask expansion from crop geometry.
    expanded = mask.filter(ImageFilter.MaxFilter(settings["expand"] * 2 + 1))
    crop = square_crop(expanded.getbbox(), source.size, settings["context"])
    source.save(output / "source.png")
    mask.save(output / "mask.png")
    transforms = {}
    for job in settings["jobs"]:
        box = crop if job["crop"] else (0, 0, source.width, source.height)
        generation_mask = expanded if job["expand"] else mask
        folder = output / job["id"]
        folder.mkdir(exist_ok=True)
        source.crop(box).resize((settings["size"],) * 2, Image.Resampling.LANCZOS).save(
            folder / "source.png"
        )
        generation_mask.crop(box).resize((settings["size"],) * 2, Image.Resampling.NEAREST).save(
            folder / "mask.png"
        )
        generation_mask.save(folder / "generation-mask-original.png")
        transforms[job["id"]] = {
            "box": list(box),
            "original_size": list(source.size),
            "working_size": settings["size"],
            "working_source_sha256": bench.sha256(folder / "source.png"),
            "generation_mask_sha256": bench.sha256(folder / "mask.png"),
        }
    bench.write_json(output / "transforms.json", transforms)
    return transforms


def render(output, settings):
    import numpy as np
    from PIL import Image

    source = Image.open(output / "source.png").convert("RGB")
    mask_image = Image.open(output / "mask.png").convert("L")
    source_pixels = np.array(source)
    mask = np.array(mask_image) >= 128
    distance = feather.inward_distance(mask)
    transforms = json.loads((output / "transforms.json").read_text())
    reports = []
    cards = []
    for job in settings["jobs"]:
        ident = job["id"]
        folder = output / ident
        raw_path = folder / "prediction/raw.png"
        if not raw_path.is_file() or not (folder / "prediction/report.json").is_file():
            cards.append(
                f"<article><h2>{ident}</h2><p>Pending or failed; see generation.log.</p></article>"
            )
            continue
        box = tuple(transforms[ident]["box"])
        with Image.open(raw_path) as im:
            if im.size != (settings["size"],) * 2:
                raise ValueError(f"Unexpected raw dimensions: {ident}")
            patch = im.convert("RGB").resize(
                (box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS
            )
        raw = source.copy()
        raw.paste(patch, box[:2])
        raw.save(folder / "mapped-raw.png")
        raw_pixels = np.array(raw)
        _, field, _ = colour.correction_field(source_pixels, raw_pixels, mask)
        adjusted = colour.corrected_prediction(raw_pixels, field, mask, distance)
        variants = []
        for name, pixels, width in (
            ("hard", raw_pixels, 0),
            ("feather2", raw_pixels, 2),
            ("local-feather2", adjusted, 2),
        ):
            alpha = Image.fromarray(feather.inward_alpha(mask, distance, width))
            final = Image.composite(Image.fromarray(pixels), source, alpha)
            outside = int(np.any(np.array(final) != source_pixels, axis=2)[~mask].sum())
            if outside:
                raise RuntimeError(f"Protected pixels changed: {ident}/{name}")
            final.save(folder / f"{name}.png")
            bbox = mask_image.getbbox()
            final.crop(
                (
                    max(0, bbox[0] - 24),
                    max(0, bbox[1] - 24),
                    min(source.width, bbox[2] + 24),
                    min(source.height, bbox[3] + 24),
                )
            ).save(folder / f"{name}-crop.png")
            variants.append(
                {
                    "name": name,
                    "outside_changed_pixels": outside,
                    "sha256": bench.sha256(folder / f"{name}.png"),
                }
            )
        reports.append(
            {
                "id": ident,
                "transform": transforms[ident],
                "variants": variants,
                "raw_sha256": bench.sha256(raw_path),
                "inference": json.loads((folder / "prediction/report.json").read_text()),
            }
        )
        media = "".join(
            f'<div><h3>{v["name"]}</h3><a href="{ident}/{v["name"]}.png"><img src="{ident}/{v["name"]}-crop.png"></a></div>'
            for v in variants
        )
        cards.append(
            f'<article><h2>{ident}</h2><p>Crop box: {box}</p><a href="{ident}/source.png">Working source</a> · <a href="{ident}/mask.png">Generation mask</a> · <a href="{ident}/mapped-raw.png">Mapped raw</a><div class="variants">{media}</div></article>'
        )
    bench.write_json(
        output / "report.json",
        {
            "settings": settings,
            "completed": len(reports),
            "results": reports,
            "note": "Same seed at working resolution; cropping/resizing changes spatial noise alignment. Pixel preservation is not a quality score.",
        },
    )
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Inpainting context comparison</title><style>body{background:#111;color:#eee;font:16px system-ui;margin:24px}article{background:#222;padding:16px;margin:16px 0}a{color:#9cf}.variants{display:flex;overflow:auto;gap:16px}img{width:320px}p{max-width:90ch}</style><h1>Crop/context and generation-mask expansion</h1><p>'
        + html.escape(settings["prompt"])
        + '</p><p>Every final output uses the ORIGINAL painted selection. Expanded masks affect generation only. Full and cropped cases share seed, scale, steps and model; cropped cases share a common crop. Same seed does not align noise to the original image after cropping. Inspect object completeness, old-object ghosting, colour and seams. Local correction can tint object edges.</p><a href="source.png">Original source</a> · <a href="mask.png">Original selection</a>'
        + "".join(cards)
    )
    if not (output / "review.csv").exists():
        (output / "review.csv").write_text(
            "case,variant,seam_0_5,object_0_5,colour_0_5,ghosting_0_5,overall_0_5,notes\n"
            + "".join(
                f"{j['id']},{v},,,,,,\n"
                for j in settings["jobs"]
                for v in ("hard", "feather2", "local-feather2")
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", type=Path, help="Completed original ControlNet experiment; default latest."
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--source", type=Path, help="Optional original-resolution source; supply with --mask."
    )
    parser.add_argument("--mask", type=Path)
    parser.add_argument(
        "--cases", nargs="+", help="Subset of case IDs, e.g. full-expand24 with --expand 24."
    )
    parser.add_argument("--assets", type=Path)
    parser.add_argument(
        "--expand", type=int, default=16, help="Generation-mask expansion in ORIGINAL pixels."
    )
    parser.add_argument(
        "--context",
        type=int,
        default=32,
        help="Crop padding beyond expanded selection, ORIGINAL pixels.",
    )
    parser.add_argument("--scale", type=float, default=0.65)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--size", type=int, choices=(256, 512, 768), default=512)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        if not 1 <= args.expand <= 64 or not 16 <= args.context <= 256:
            raise ValueError("Use expansion 1–64px and context 16–256px.")
        if (
            not math.isfinite(args.scale)
            or not 0 < args.scale <= 1.5
            or not 0 <= args.seed < 2**32
            or args.timeout < 1
        ):
            raise ValueError("Invalid scale, seed or timeout.")
        run = (args.run or feather.latest_run()).expanduser().resolve()
        original = json.loads((run / "experiment.json").read_text())
        if not isinstance(original.get("prompt"), str) or not 1 <= len(original["prompt"]) <= 4000:
            raise ValueError("Saved experiment needs a prompt of 1–4000 characters.")
        if (args.source is None) != (args.mask is None):
            raise ValueError("Supply both --source and --mask.")
        source = (args.source or run / "source.png").expanduser().resolve()
        mask = (args.mask or run / "mask.png").expanduser().resolve()
        selected_jobs = select_jobs(args.expand, args.cases)
        for path in (source, mask):
            if not path.is_file() or path.stat().st_size > 20 * 1024**2:
                raise ValueError("Saved source/mask missing or larger than 20MiB.")
        assets = args.assets
        if assets is None:
            choices = list((bench.PROJECT / "data/image-generation").glob("*/apple/models"))
            if len(choices) != 1:
                raise ValueError("Select --assets explicitly.")
            assets = choices[0]
        assets = assets.expanduser().resolve()
        encoder, mlx = assets.parent / "encoder/bin/python", assets.parent / "mlx/bin/python"
        cpu = feather.cpu_python()
        weights = bench.PROJECT / "data/model-tests/z-image-controlnet-inpaint/weights"
        adapter = weights / bench.ADAPTER["file"]
        for path in (
            encoder,
            mlx,
            assets / "base/vae",
            assets / "text-encoder-quanto-int8/conversion.json",
            assets / "transformer-mlx-q8/conversion.json",
            adapter,
        ):
            if not path.exists():
                raise ValueError(
                    f"Missing installed asset: {path}. No automatic downloads in this experiment."
                )
        if cpu is None:
            raise ValueError("No existing Python runtime with NumPy/Pillow found.")
        settings = {
            "version": 1,
            "experiment": "crop-context",
            "prompt": original["prompt"],
            "size": args.size,
            "steps": 8,
            "control_bits": 8,
            "seed": args.seed,
            "scale": args.scale,
            "expand": args.expand,
            "context": args.context,
            "jobs": selected_jobs,
            "source_path": str(source),
            "mask_path": str(mask),
            "adapter": bench.ADAPTER,
            "run": str(run),
            "assets": str(assets),
            "source_sha256": bench.sha256(source),
            "mask_sha256": bench.sha256(mask),
            "original_experiment_sha256": bench.sha256(run / "experiment.json"),
            "code_sha256": {
                name: bench.sha256(HERE / name)
                for name in (
                    "compare_inpaint_context.py",
                    "benchmark_inpainting.py",
                    "_inpainting_worker.py",
                    "compare_inpaint_feather.py",
                    "compare_inpaint_colour.py",
                )
            },
            "encoder_worker_sha256": bench.sha256(
                bench.PROJECT / "backend/app/services/images/apple_image_worker.py"
            ),
            "base_manifest_sha256": bench.sha256(assets / "transformer-mlx-q8/conversion.json"),
            "encoder_manifest_sha256": bench.sha256(
                assets / "text-encoder-quanto-int8/conversion.json"
            ),
            "vae_sha256": {
                str(p.relative_to(assets / "base/vae")): bench.sha256(p)
                for p in sorted((assets / "base/vae").rglob("*.safetensors"))
            },
        }
        if args.dry_run:
            print(json.dumps(settings, indent=2))
            return
        output = (
            (
                args.output
                or bench.PROJECT
                / "data/model-tests/z-image-context-inpaint/results"
                / time.strftime("%Y%m%d-%H%M%S")
            )
            .expanduser()
            .resolve()
        )
        if (
            run.is_relative_to(output)
            or output.is_relative_to(assets)
            or assets.is_relative_to(output)
            or source.is_relative_to(output)
            or mask.is_relative_to(output)
        ):
            raise ValueError(
                "Choose a separate output outside input run parents and installed assets."
            )
        manifest = output / "experiment.json"
        if (
            output.exists()
            and any(output.iterdir())
            and (not manifest.is_file() or json.loads(manifest.read_text()) != settings)
        ):
            raise ValueError(
                "Output is occupied or inputs/settings/code changed; choose a new folder."
            )
        if bench.sha256(adapter) != bench.ADAPTER["sha256"]:
            raise ValueError(
                "Adapter checksum mismatch; restore the original experiment checkpoint."
            )
        output.mkdir(parents=True, exist_ok=True)
        bench.write_json(manifest, settings)
        print(
            f"Results: {output}\n{len(selected_jobs)} fresh run(s); installed models only. Final paste stays inside original mask.",
            flush=True,
        )
        # CPU helpers execute in an existing runtime; they do not import MLX/Torch.
        helper = "import importlib.util,json,sys;from pathlib import Path;s=importlib.util.spec_from_file_location('context',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);r=json.loads(sys.stdin.read());m.prepare(Path(r['source']),Path(r['mask']),Path(r['output']),r['settings']) if r['phase']=='prepare' else m.render(Path(r['output']),r['settings'])"

        def cpu_stage(phase):
            subprocess.run(
                [str(cpu), "-I", "-c", helper, str(Path(__file__).resolve())],
                input=json.dumps(
                    {
                        "phase": phase,
                        "source": str(source),
                        "mask": str(mask),
                        "output": str(output),
                        "settings": settings,
                    }
                ).encode(),
                check=True,
                timeout=120,
            )

        cpu_stage("prepare")
        cpu_stage("render")
        base = {
            "assets": str(assets),
            "output": str(output),
            "settings": settings,
            "weights": str(weights),
        }
        if not (output / "prompt.safetensors").is_file():
            bench.run_stage(encoder, {**base, "phase": "encode"}, output / "encoder.log", 600)
        try:
            for job in settings["jobs"]:
                folder = output / job["id"]
                (folder / "prediction").mkdir(exist_ok=True)
                if (folder / "prediction/raw.png").is_file() and (
                    folder / "prediction/report.json"
                ).is_file():
                    continue
                shutil.copyfile(output / "prompt.safetensors", folder / "prompt.safetensors")
                generation_job = {
                    "id": "prediction",
                    "method": "controlnet",
                    "seed": args.seed,
                    "control_scale": args.scale,
                }
                bench.run_stage(
                    mlx,
                    {**base, "output": str(folder), "phase": "generate", "job": generation_job},
                    folder / "generation.log",
                    args.timeout,
                )
                cpu_stage("render")
        finally:
            cpu_stage("render")
        print(f"Gallery: {output / 'index.html'}", flush=True)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

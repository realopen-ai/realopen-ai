#!/usr/bin/env python3
"""Upscale a completed Z-Image test suite using tiled RealESRGAN_x4plus or SPAN.

Works with Diffusers and MLX suite reports. Originals stay
unchanged. First run downloads 67 MB of pinned weights and isolated dependencies.
"""

import argparse
import csv
import hashlib
import html
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PACKAGES = (
    "torch==2.15.0",
    "torchvision==0.29.2",
    "spandrel==0.4.2",
    "pillow==13.0.0",
    "numpy==2.5.5",
    "psutil==7.2.2",
)
MODEL_SHA = "4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1"
MODEL_URL = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth"


MODELS = {
    "realesrgan": {
        "title": "RealESRGAN_x4plus",
        "file": "RealESRGAN_x4plus.pth",
        "sha256": MODEL_SHA,
        "size": 67040989,
        "url": MODEL_URL,
    },
    "span": {
        "title": "SPAN x4 ch48 (official checkpoint)",
        "file": "4x-spanx4_ch48.safetensors",
        "sha256": "80abb88a936bccaeb89076e2dc0cb71871fcb7c725bb479c0cc7a95e1e5e3362",
        "size": 8965736,
        "url": "https://github.com/OpenModelDB/model-hub/releases/download/span/4x-spanx4_ch48.safetensors",
    },
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, data):
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def prepare_runtime(root, model_name="realesrgan"):
    runtime = root / "runtime"
    python = runtime / "bin/python"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True)
    wanted = dict(item.split("==") for item in PACKAGES)
    code = (
        "from importlib.metadata import version; import json; print(json.dumps({p:version(p) for p in "
        + repr(list(wanted))
        + "}))"
    )
    probe = subprocess.run(
        [str(python), "-I", "-c", code], check=False, capture_output=True, text=True
    )
    if probe.returncode or json.loads(probe.stdout) != wanted:
        print("Preparing isolated upscaling environment…", flush=True)
        subprocess.run([str(python), "-I", "-m", "pip", "install", *PACKAGES], check=True)
    helper_path = Path(__file__).with_name("download_models.py")
    spec = importlib.util.spec_from_file_location("model_downloader", helper_path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    model = MODELS[model_name]
    helper.download(
        root,
        {
            "path": "weights/" + model["file"],
            "size": model["size"],
            "sha256": model["sha256"],
            "git_sha1": None,
            "url": model["url"],
        },
    )
    return python, root / "weights" / model["file"]


def suite_entries(source):
    mlx_report = source / "suite-report.json"
    mlx = mlx_report.is_file()
    report = mlx_report if mlx else source / "suite.json"
    if not report.is_file():
        raise ValueError(f"Missing suite report: {report}")
    payload = json.loads(report.read_text())
    results = payload["results"]
    if (
        not results
        or (mlx and payload["completed"] != payload["total"])
        or any(item.get("status", "complete") != "complete" for item in results)
    ):
        raise ValueError(
            "The source suite is not complete. Wait for generation to finish, then rerun."
        )
    titles = {c["id"]: c["title"] for c in payload.get("settings", {}).get("cases", [])}
    entries = []
    for result in results:
        case_id = result["id"]
        if not case_id or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in case_id):
            raise ValueError("Unexpected case ID in suite report.")
        image = (source / "images" if mlx else source) / case_id / "image.png"
        if not image.is_file():
            raise ValueError(f"Missing source image: {image}")
        entries.append(
            {
                "id": case_id,
                "title": result.get("title", titles.get(case_id, case_id)),
                "prompt": result["prompt"],
                "source": str(image),
            }
        )
    if len({entry["id"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate source case IDs.")
    return entries


def upscale_tiled(model, image, device, dtype, tile, pad, progress=None):
    """Keep the full input/output on CPU; only a contextual tile occupies GPU memory."""
    import torch

    _, _, height, width = image.shape
    scale = model.scale
    output = torch.empty((1, 3, height * scale, width * scale), dtype=torch.float32)
    count = ((height + tile - 1) // tile) * ((width + tile - 1) // tile)
    done = 0
    for y in range(0, height, tile):
        for x in range(0, width, tile):
            x1, y1 = min(x + tile, width), min(y + tile, height)
            left, top = max(x - pad, 0), max(y - pad, 0)
            right, bottom = min(x1 + pad, width), min(y1 + pad, height)
            patch = image[:, :, top:bottom, left:right].to(device=device, dtype=dtype)
            with torch.inference_mode():
                enlarged = model(patch)
            if not torch.isfinite(enlarged).all():
                raise RuntimeError("Upscaler produced non-finite pixels. Retry with --fp32.")
            cropped = enlarged[
                :,
                :,
                (y - top) * scale : (y1 - top) * scale,
                (x - left) * scale : (x1 - left) * scale,
            ]
            output[:, :, y * scale : y1 * scale, x * scale : x1 * scale] = cropped.float().cpu()
            del patch, enlarged, cropped
            done += 1
            if progress:
                progress(done, count)
    return output.clamp_(0, 1)


def write_gallery(output, records, report):
    write_json(output / "upscale-report.json", {**report, "images": records})
    with (output / "summary.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case", "upscale_seconds", "input_size", "output_size", "cached"])
        for item in records:
            writer.writerow(
                [
                    item["id"],
                    item["upscale_seconds"],
                    item["input_size"],
                    item["output_size"],
                    item["cached"],
                ]
            )
    cards = []
    for item in records:
        media = "".join(
            f'<figure><a href="{item["id"]}/{name}"><img loading="lazy" src="{item["id"]}/{name}" alt="{label}"></a><figcaption>{label}</figcaption></figure>'
            for name, label in (
                ("original.png", "Original"),
                ("lanczos-x4.png", "Lanczos 4×"),
                ("image-x4.png", report["model"] + " 4×"),
            )
        )
        cards.append(
            f"<article><h2>{html.escape(item['title'])}</h2><p>{item['upscale_seconds']:.2f}s inference · "
            f'{html.escape(str(item["output_size"]))} pixels</p><div class="row">{media}</div>'
            f"<p>{html.escape(item['prompt'])}</p></article>"
        )
    (output / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{html.escape(report['model'])} upscale comparisons</title>"
        "<style>body{margin:24px;background:#17171b;color:#eee;font:16px/1.5 system-ui}"
        "article{margin:24px 0;padding:20px;background:#25252b;border-radius:12px}.row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}"
        "figure{margin:0}img{width:100%;height:auto}a{color:#acd1ff}p{overflow-wrap:anywhere}@media(max-width:700px){.row{grid-template-columns:1fr}}</style>"
        f"<h1>{html.escape(report['model'])} comparisons</h1><p>Originals are preserved. Click images to inspect at full resolution. "
        "Compare skin, hair, lettering, line work, and tile boundaries. A sharper image is not necessarily more accurate.</p>"
        + "".join(cards)
        + "</html>"
    )


def worker(args):
    import numpy as np
    import psutil
    import torch
    from PIL import Image, ImageOps
    from spandrel import ImageModelDescriptor, ModelLoader

    if args.device == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError(
            "Metal is unavailable. Run on Apple Silicon, or explicitly use --device cpu."
        )
    model_spec = MODELS[args.model]
    if sha256(args.weights) != model_spec["sha256"]:
        raise RuntimeError("Upscaler checkpoint checksum mismatch.")
    torch.set_num_threads(4)
    started = time.monotonic()
    # Restricted checkpoint loading; no arbitrary pickle globals.
    if args.weights.suffix == ".safetensors":
        from safetensors.torch import load_file

        state = load_file(str(args.weights))
    else:
        state = torch.load(args.weights, map_location="cpu", weights_only=True)
        state = state.get("params_ema", state.get("params", state))
    model = ModelLoader().load_from_state_dict(state)
    del state
    if not isinstance(model, ImageModelDescriptor) or model.scale != 4:
        raise RuntimeError("Expected a 4× image upscaling model.")
    dtype = torch.float32 if args.fp32 or args.device == "cpu" else torch.float16
    model.to(device=args.device, dtype=dtype).eval()
    load_seconds = time.monotonic() - started
    records = []
    process = psutil.Process()
    peaks = {"rss_bytes": 0, "metal_allocated_bytes": 0, "metal_driver_bytes": 0}
    stop = threading.Event()

    def monitor():
        while not stop.is_set():
            peaks["rss_bytes"] = max(peaks["rss_bytes"], process.memory_info().rss)
            if args.device == "mps":
                peaks["metal_allocated_bytes"] = max(
                    peaks["metal_allocated_bytes"], torch.mps.current_allocated_memory()
                )
                peaks["metal_driver_bytes"] = max(
                    peaks["metal_driver_bytes"], torch.mps.driver_allocated_memory()
                )
            stop.wait(0.2)

    sampler = threading.Thread(target=monitor, daemon=True)
    sampler.start()
    report = {
        "model": model_spec["title"],
        "weights_sha256": model_spec["sha256"],
        "model_load_seconds": load_seconds,
        "device": args.device,
        "dtype": str(dtype),
        "tile": args.tile,
        "context_padding": args.pad,
        "memory_note": "Sampled process/Metal peaks overlap; do not add them.",
    }
    try:
        for index, entry in enumerate(suite_entries(args.source), 1):
            folder = args.output / entry["id"]
            folder.mkdir(exist_ok=True)
            source = Path(entry["source"])
            signature = {
                "source_sha256": sha256(source),
                "model_sha256": model_spec["sha256"],
                "tile": args.tile,
                "pad": args.pad,
                "device": args.device,
                "dtype": str(dtype),
            }
            metadata = folder / "upscale.json"
            print(f"\n[{index}] {entry['title']}", flush=True)
            cached = None
            if metadata.exists() and not args.force:
                previous = json.loads(metadata.read_text())
                if previous["signature"] != signature:
                    raise ValueError(
                        "Existing upscale settings differ. Use a new --output folder or --force."
                    )
                valid = set(previous["output_hashes"]) == {
                    "original.png",
                    "image-x4.png",
                    "lanczos-x4.png",
                }
                for name, digest in previous["output_hashes"].items():
                    path = folder / name
                    if not path.is_file() or sha256(path) != digest:
                        valid = False
                        break
                if valid:
                    cached = previous["record"]
            if cached:
                records.append({**cached, "cached": True})
                print("Reused verified upscale.", flush=True)
            else:
                with Image.open(source) as original:
                    image = ImageOps.exif_transpose(original).convert("RGB")
                if image.width > 2048 or image.height > 2048:
                    raise ValueError(
                        "This test script supports source images up to 2048 pixels per side."
                    )
                image.save(folder / "original.png")
                array = np.asarray(image, dtype=np.float32) / 255.0
                tensor = torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0)
                image_started = time.monotonic()
                enlarged = upscale_tiled(
                    model,
                    tensor,
                    args.device,
                    dtype,
                    args.tile,
                    args.pad,
                    lambda done, total: print(f"Tile {done}/{total}", flush=True),
                )
                if args.device == "mps":
                    torch.mps.synchronize()
                seconds = time.monotonic() - image_started
                pixels = enlarged.squeeze(0).permute(1, 2, 0).mul(255).round().byte().numpy()
                Image.fromarray(pixels).save(folder / "image-x4.png")
                image.resize((image.width * 4, image.height * 4), Image.Resampling.LANCZOS).save(
                    folder / "lanczos-x4.png"
                )
                record = {
                    **entry,
                    "upscale_seconds": seconds,
                    "input_size": [image.width, image.height],
                    "output_size": [image.width * 4, image.height * 4],
                    "cached": False,
                }
                hashes = {
                    name: sha256(folder / name)
                    for name in ("original.png", "image-x4.png", "lanczos-x4.png")
                }
                write_json(
                    metadata, {"signature": signature, "record": record, "output_hashes": hashes}
                )
                records.append(record)
                del tensor, enlarged, pixels, array
                if args.device == "mps":
                    torch.mps.empty_cache()
                print(f"Upscaled in {seconds:.2f}s.", flush=True)
            write_gallery(args.output, records, {**report, "memory": dict(peaks)})
    finally:
        stop.set()
        sampler.join(timeout=2)
        write_gallery(
            args.output,
            records,
            {**report, "memory": peaks, "worker_seconds": time.monotonic() - started},
        )
    print(f"\nGallery: {args.output / 'index.html'}", flush=True)


def main(default_kind=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=tuple(MODELS), default="realesrgan")
    parser.add_argument("--kind", choices=("styles", "nsfw"), default=default_kind)
    parser.add_argument(
        "--source", type=Path, help="Source suite folder; defaults to latest matching suite"
    )
    parser.add_argument("--output", type=Path, help="Defaults to SOURCE/upscaled-realesrgan-x4plus")
    parser.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    parser.add_argument("--tile", type=int, default=256, help="Input tile size, default 256")
    parser.add_argument("--pad", type=int, default=32, help="Context around each tile, default 32")
    parser.add_argument("--fp32", action="store_true", help="Use FP32 instead of FP16")
    parser.add_argument("--device", choices=("mps", "cpu"), default="mps")
    parser.add_argument("--force", action="store_true", help="Regenerate existing upscales")
    parser.add_argument(
        "--list", action="store_true", help="List source images without installing or upscaling"
    )
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--weights", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 32 <= args.tile <= 1024 or not 0 <= args.pad <= 128:
        parser.error("--tile must be 32–1024 and --pad must be 0–128")
    args.bundle = args.bundle.expanduser().resolve()
    if args.source is None:
        if not args.kind:
            parser.error("Choose --kind styles/nsfw or --source FOLDER")
        prefix = "styles-" if args.kind == "styles" else "adult-studies-"
        candidates = sorted((args.bundle / "results").glob(prefix + "*"), reverse=True)
        if not candidates:
            parser.error(f"No {args.kind} suite found.")
        args.source = candidates[0]
    args.source = args.source.expanduser().resolve()
    entries = suite_entries(args.source)
    if args.list:
        print(f"Source: {args.source}\n{len(entries)} images:")
        for entry in entries:
            print(f"  {entry['id']}: {entry['source']}")
        return
    args.output = (
        (
            args.output
            or args.source
            / ("upscaled-realesrgan-x4plus" if args.model == "realesrgan" else "upscaled-span-x4")
        )
        .expanduser()
        .resolve()
    )
    args.output.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker(args)
        return
    runtime_root = args.bundle.parent / "upscaling"
    runtime_root.mkdir(parents=True, exist_ok=True)
    python, weights = prepare_runtime(runtime_root, args.model)
    command = [
        str(python),
        "-I",
        str(Path(__file__).resolve()),
        "--worker",
        "--source",
        str(args.source),
        "--output",
        str(args.output),
        "--model",
        args.model,
        "--weights",
        str(weights),
        "--tile",
        str(args.tile),
        "--pad",
        str(args.pad),
        "--device",
        args.device,
    ]
    if args.fp32:
        command.append("--fp32")
    if args.force:
        command.append("--force")
    print(f"Upscaling {len(entries)} images. Output: {args.output}", flush=True)
    child = subprocess.Popen(command)
    try:
        child.wait(timeout=300 * len(entries) + 600)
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
            f"Upscaler exited {child.returncode}. Completed outputs are preserved; rerun to resume."
        )


if __name__ == "__main__":
    main()

"""Controlled offline Klein reference-adherence experiment; no app/history writes.

python3 experiments/image-generation/compare_klein_references.py
Add --study order-prompt for the 12-image, three-seed follow-up.
Use --dry-run to inspect cases without loading models or creating files.
"""

import argparse
import csv
import hashlib
import html
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SUITE = HERE / "suites/klein_references.json"
ORDER_SUITE = HERE / "suites/klein_order_prompt.json"
FIXTURES = PROJECT / "data/model-tests/klein-reference-validation"


def sha(path):
    with Path(path).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def suite_cases(only=None, *, study="baseline", seeds=None):
    if study not in {"baseline", "order-prompt"}:
        raise ValueError("Choose baseline or order-prompt.")
    if study == "baseline":
        if seeds is not None:
            raise ValueError(
                "Use --study order-prompt with --seeds; baseline uses --seed."
            )
        cases = json.loads(SUITE.read_text())["cases"]
    else:
        seeds = [42, 123, 2026] if seeds is None else seeds
        if (
            not seeds
            or len(seeds) > 12
            or len(set(seeds)) != len(seeds)
            or any(type(seed) is not int or not 0 <= seed < 2**32 for seed in seeds)
        ):
            raise ValueError("Choose one to twelve distinct 32-bit seeds.")
        conditions = json.loads(ORDER_SUITE.read_text())["cases"]
        cases = [
            {
                **case,
                "base_id": case["id"],
                "id": f"{case['id']}-seed-{seed}",
                "title": f"{case['title']} · seed {seed}",
                "seed": seed,
                "study": study,
            }
            for seed in seeds
            for case in conditions
        ]
    allowed = {case["id"] for case in cases} | {
        case.get("base_id", case["id"]) for case in cases
    }
    if only and set(only) - allowed:
        raise ValueError("Unknown case. Use --dry-run to list case IDs.")
    return [
        case
        for case in cases
        if not only or case["id"] in only or case.get("base_id") in only
    ]


def reference_box(value):
    try:
        box = [float(part) for part in value.split(",")]
        if (
            len(box) != 4
            or not 0 <= box[0] < box[2] <= 1
            or not 0 <= box[1] < box[3] <= 1
        ):
            raise ValueError
        return box
    except ValueError:
        raise argparse.ArgumentTypeError(
            "Use normalized left,top,right,bottom coordinates between 0 and 1."
        ) from None


def conditioning_checks(report, reference_count, steps):
    rows = report.get("reference_diagnostics", [])
    if reference_count < 1 or len(rows) != reference_count:
        return False
    expected = {
        str(10 + 10 * index): row["expected_tokens"] for index, row in enumerate(rows)
    }
    total = sum(expected.values())
    return (
        all(
            row["number"] == index + 1
            and row["expected_tokens"] > 0
            and row["expected_t_coordinate"] == 10 + 10 * index
            and row["actual_tokens"] == row["expected_tokens"]
            and row["latent_finite"]
            for index, row in enumerate(rows)
        )
        and report.get("conditioning_t_counts") == expected
        and report.get("conditioning_shape", [0, -1])[1] == total
        and len(report.get("denoising", [])) == steps
        and all(
            step["step"] == index + 1
            and step["reference_tokens"] == total
            and step["reference_t_counts"] == expected
            for index, step in enumerate(report["denoising"])
        )
    )


def ensure_file_limit(minimum=4096):
    """MLX lazily opens the imported per-tensor files; shells may allow only 256."""
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft != resource.RLIM_INFINITY and soft < minimum:
        target = minimum if hard == resource.RLIM_INFINITY else min(minimum, hard)
        if target < minimum:
            raise RuntimeError(
                f"This worker needs {minimum} open files to load the Klein checkpoint, but its hard limit is {hard}."
            )
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        except (OSError, ValueError) as exc:
            raise RuntimeError(
                f"Could not raise this worker's open-file limit from {soft} to {target}: {exc}"
            ) from exc
    current, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    return {
        "inherited_soft": soft,
        "worker_soft": current,
        "hard": hard,
        "minimum_required": minimum,
    }


def native_model(adapter, cls):
    """Keep identical loaded arrays while using the actual installed native class."""
    from mlx import nn

    model = cls.__new__(cls)
    nn.Module.__init__(model)
    dict.update(model, adapter)
    model.__dict__.update(adapter.__dict__)
    return model


def inference(request):
    # This branch runs only in the existing isolated MLX Python process.
    file_limits = ensure_file_limit()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    import importlib.metadata

    import mlx.core as mx
    import numpy as np
    from mflux.callbacks.instances.memory_saver import MemorySaver
    from mflux.models.flux2.variants import Flux2KleinEdit
    from mflux.models.flux2.variants.edit.flux2_klein_edit_helpers import (
        _Flux2KleinEditHelpers as Helpers,
    )
    from PIL import Image

    production = load_module(
        "klein_experiment_production",
        PROJECT / "backend/app/services/images/klein_image_worker.py",
    )
    folder = Path(request["output"]).parent
    report = {
        "engine": request["engine"],
        "file_descriptor_limits": file_limits,
        "reference_diagnostics": [],
        "denoising": [],
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("mflux", "mlx", "transformers")
        },
    }
    report["loop_source_sha256"] = sha(sys.modules[Flux2KleinEdit.__module__].__file__)
    original_prepare = Helpers.prepare_reference_image
    original_conditioning = Helpers.prepare_reference_image_conditioning
    original_predict = Flux2KleinEdit._predict
    original_encode = Flux2KleinEdit._encode_prompt_pair

    def ids_summary(ids):
        values, counts = np.unique(np.asarray(ids[0, :, 0]), return_counts=True)
        return {str(int(value)): int(count) for value, count in zip(values, counts)}

    def trace_prepare(image):
        prepared = original_prepare(image)
        index = len(report["reference_diagnostics"])
        path = folder / f"conditioning-image-{index + 1}.png"
        prepared.save(path)
        report["reference_diagnostics"].append(
            {
                "number": index + 1,
                "input_path": request["references"][index],
                "width": prepared.width,
                "height": prepared.height,
                "pixels_sha256": hashlib.sha256(prepared.tobytes()).hexdigest(),
                "conditioning_image": path.name,
                "expected_tokens": (prepared.width // 16) * (prepared.height // 16),
                "expected_t_coordinate": 10 + 10 * index,
            }
        )
        return prepared

    def trace_conditioning(**kwargs):
        latents, ids = original_conditioning(**kwargs)
        mx.eval(latents, ids)
        report["conditioning_shape"] = list(latents.shape)
        report["conditioning_t_counts"] = ids_summary(ids)
        offset = 0
        for row in report["reference_diagnostics"]:
            count = report["conditioning_t_counts"].get(
                str(row["expected_t_coordinate"]), 0
            )
            row["actual_tokens"] = count
            values = np.asarray(latents[:, offset : offset + count].astype(mx.float32))
            row["latent_sha256"] = hashlib.sha256(values.tobytes()).hexdigest()
            row["latent_finite"] = bool(np.isfinite(values).all())
            row["latent_std"] = float(values.std()) if count else 0
            offset += count
        return latents, ids

    def trace_predict(self, transformer):
        predict = original_predict(self, transformer)

        def traced(**kwargs):
            ids = kwargs["image_latent_ids"]
            report["denoising"].append(
                {
                    "step": len(report["denoising"]) + 1,
                    "reference_tokens": int(kwargs["image_latents"].shape[1]),
                    "reference_t_counts": ids_summary(ids),
                    "output_tokens": int(kwargs["latents"].shape[1]),
                    "text_tokens": int(kwargs["prompt_embeds"].shape[1]),
                }
            )
            if len(report["denoising"]) == 1:
                initial = np.asarray(kwargs["latents"].astype(mx.float32))
                report["initial_latents_sha256"] = hashlib.sha256(
                    initial.tobytes()
                ).hexdigest()
            return predict(**kwargs)

        return traced

    def trace_encode(self, **kwargs):
        result = original_encode(self, **kwargs)
        mx.eval(*[value for value in result if value is not None])
        report["prompt_embeddings_shape"] = list(result[0].shape)
        report["prompt_embeddings_sha256"] = hashlib.sha256(
            np.asarray(result[0].astype(mx.float32)).tobytes()
        ).hexdigest()
        return result

    Helpers.prepare_reference_image = staticmethod(trace_prepare)
    Helpers.prepare_reference_image_conditioning = staticmethod(trace_conditioning)
    Flux2KleinEdit._predict = trace_predict
    Flux2KleinEdit._encode_prompt_pair = trace_encode
    mx.reset_peak_memory()
    started = time.monotonic()
    try:
        if request["engine"] == "production":
            production.generate(request)
        else:
            adapter = production.validate_bundle(
                Path(request["model_root"]), editing=True
            )
            model = native_model(adapter, Flux2KleinEdit)
            del adapter
            # Same memory budget/cache setting; native encoding lifecycle/loop.
            model.callbacks.register(
                MemorySaver(
                    model, keep_transformer=False, cache_limit_bytes=256 * 1024**2
                )
            )
            result = model.generate_image(
                seed=request["seed"],
                prompt=request["prompt"],
                image_paths=request["references"],
                width=request["width"],
                height=request["height"],
                num_inference_steps=request["steps"],
                scheduler="flow_match_euler_discrete",
                use_kv_cache=False,
            )
            result.image.save(request["output"])
        with Image.open(request["output"]) as image:
            if image.mode != "RGB" or image.size != (
                request["width"],
                request["height"],
            ):
                raise RuntimeError("Invalid generation output.")
        valid = conditioning_checks(
            report, len(request["references"]), request["steps"]
        )
        report.update(
            {
                "technical_checks_passed": valid,
                "quality_verdict": "UNSCORED: visually check the requested bottle/people; token checks do not prove adherence.",
                "seconds": time.monotonic() - started,
                "peak_mlx_bytes": mx.get_peak_memory(),
                "image_sha256": sha(request["output"]),
                "fingerprint": request["fingerprint"],
            }
        )
        write_json(folder / "report.json", report)
        if not valid:
            raise RuntimeError(
                "A reference did not reach conditioning/denoising with the expected tokens. Inspect report.json."
            )
    except Exception as exc:
        report.update(
            {
                "technical_checks_passed": False,
                "error": str(exc),
                "seconds": time.monotonic() - started,
                "fingerprint": request["fingerprint"],
            }
        )
        # Preserve the original worker failure even when reporting also fails.
        import traceback

        traceback.print_exception(exc)
        try:
            write_json(folder / "report.json", report)
        except OSError as reporting_error:
            print(
                f"Could not save partial diagnostics: {reporting_error}",
                file=sys.stderr,
            )
        raise
    finally:
        Helpers.prepare_reference_image = staticmethod(original_prepare)
        Helpers.prepare_reference_image_conditioning = staticmethod(
            original_conditioning
        )
        Flux2KleinEdit._predict = original_predict
        Flux2KleinEdit._encode_prompt_pair = original_encode


def stop(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        except ProcessLookupError:
            process.wait()


def run_worker(python, request, timeout):
    folder = Path(request["output"]).parent
    write_json(folder / "request.json", request)
    print(f"Running {folder.name}; progress: {folder / 'generation.log'}", flush=True)
    with (folder / "generation.log").open("w") as log:
        process = subprocess.Popen(
            [
                str(python),
                "-B",
                "-I",
                str(Path(__file__).resolve()),
                "--worker",
                str(folder / "request.json"),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=timeout)
        finally:
            stop(process)
    if code:
        raise RuntimeError(f"Worker exited {code}; see generation.log.")
    report = json.loads((folder / "report.json").read_text())
    if not report["technical_checks_passed"]:
        raise RuntimeError("Reference conditioning checks failed.")
    return report


def compare_loops(output):
    from PIL import Image, ImageChops, ImageStat

    a, b = (output / name for name in ("three-original", "three-native-loop"))
    if not all(
        (folder / "report.json").is_file() and (folder / "image.png").is_file()
        for folder in (a, b)
    ):
        return None
    first, second = (
        json.loads((folder / "report.json").read_text()) for folder in (a, b)
    )
    if not first.get("technical_checks_passed") or not second.get(
        "technical_checks_passed"
    ):
        return None
    with Image.open(a / "image.png") as left, Image.open(b / "image.png") as right:
        if left.size != right.size:
            return None
        difference = ImageChops.difference(left, right)
        comparison = {
            "initial_noise_equal": first["initial_latents_sha256"]
            == second["initial_latents_sha256"],
            "prompt_embeddings_equal": first["prompt_embeddings_sha256"]
            == second["prompt_embeddings_sha256"],
            "reference_latents_equal": [
                row["latent_sha256"] for row in first["reference_diagnostics"]
            ]
            == [row["latent_sha256"] for row in second["reference_diagnostics"]],
            "output_pixels_equal": difference.getbbox() is None,
            "mean_absolute_pixel_difference": sum(ImageStat.Stat(difference).mean) / 3,
            "scope": "Same imported arrays. This isolates the production wrapper/native loop, not importer correctness, quantization quality, or a different backend.",
        }
    write_json(output / "loop-comparison.json", comparison)
    return comparison


def seed_matrix(cases):
    """Pair the four conditions by seed, without assigning automatic quality scores."""
    if not any(case.get("study") == "order-prompt" for case in cases):
        return ""
    columns = list(dict.fromkeys(case["base_id"] for case in cases))
    seeds = list(dict.fromkeys(case["seed"] for case in cases))
    lookup = {(case["seed"], case["base_id"]): case for case in cases}
    titles = {
        case["base_id"]: f"{case['order']} / {case['prompt_style']}" for case in cases
    }
    header = (
        "<tr><th>Seed</th>"
        + "".join("<th>" + html.escape(titles[key]) + "</th>" for key in columns)
        + "</tr>"
    )
    rows = []
    for seed in seeds:
        cells = []
        for column in columns:
            case = lookup.get((seed, column))
            cells.append(
                f'<td><a href="{case["id"]}/image.png"><img loading="lazy" style="min-width:180px;width:260px" src="{case["id"]}/image.png" alt="{html.escape(case["title"], quote=True)}"></a></td>'
                if case
                else "<td>Not selected</td>"
            )
        rows.append(f"<tr><th>{seed}</th>" + "".join(cells) + "</tr>")
    return (
        '<h2>Paired seed comparison</h2><p>Each row starts from the same seed across all four conditions. Original outputs; no upscaling. Assess bottle presence and book removal visually.</p><div style="overflow-x:auto"><table cellpadding="8">'
        + header
        + "".join(rows)
        + "</table></div>"
    )


def gallery(output, cases, statuses):
    esc = html.escape
    cards = []
    for case in cases:
        folder = output / case["id"]
        refs = "".join(
            f'<figure><a href="{case["id"]}/reference-{index + 1}.png"><img src="{case["id"]}/reference-{index + 1}.png"></a><figcaption>Image {index + 1}: {esc(role)}</figcaption></figure>'
            for index, role in enumerate(case["references"])
        )
        result = (
            f'<a href="{case["id"]}/image.png"><img class="result" src="{case["id"]}/image.png"></a>'
            if (folder / "image.png").is_file()
            else "<p>No completed image.</p>"
        )
        cards.append(
            f'<section><h2>{esc(case["title"])}</h2><p>{esc(statuses.get(case["id"], "Pending"))}</p><div class="refs">{refs}</div><p>{esc(case["prompt"])}</p>{result}<p><b>Review:</b> {esc(case["check"])}</p><p><a href="{case["id"]}/report.json">Conditioning / timing</a> · <a href="{case["id"]}/request.json">Exact request</a> · <a href="{case["id"]}/generation.log">Log</a></p></section>'
        )
    comparison = (
        json.loads((output / "loop-comparison.json").read_text())
        if (output / "loop-comparison.json").exists()
        else None
    )
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Klein reference adherence</title><style>body{margin:24px auto;padding:0 16px;max-width:1500px;background:#111217;color:#eee;font:15px/1.5 system-ui}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr));gap:20px}section{padding:18px;background:#1c1e26;border-radius:14px}img{display:block;max-width:100%;background:white}.result{width:100%}.refs{display:flex;gap:10px}figure{margin:0;flex:1;min-width:0}figure img{height:140px;width:100%;object-fit:contain}a{color:#9dc7ff}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Klein reference adherence</h1><p>Same seed, resolution and steps. Original outputs; no upscaling. Technical checks establish that reference tokens reached denoising, not that the model followed the prompt. Score the visible bottle and people in review.csv. Click images to inspect them.</p><p>The cropped case changes context, object scale and token count. The native-loop comparison shares the weight importer; matching results do not prove importer correctness.</p>'
        + (
            "<h2>Production / native loop</h2><pre>"
            + esc(json.dumps(comparison, indent=2))
            + "</pre>"
            if comparison
            else ""
        )
        + seed_matrix(cases)
        + "<main>"
        + "".join(cards)
        + "</main>"
    )
    review = output / "review.csv"
    if not review.exists():
        with review.open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(
                [
                    "case",
                    "seed",
                    "reference_order",
                    "prompt_style",
                    "bottle_present_yes_no",
                    "book_removed_yes_no",
                    "bottle_recognisable_0_5",
                    "woman_identity_0_5",
                    "man_identity_0_5",
                    "holding_in_right_hand_yes_no",
                    "notes",
                ]
            )
            for case in cases:
                writer.writerow(
                    [
                        case["id"],
                        case.get("seed", "see plan.json"),
                        case.get("order", "+".join(case["references"])),
                        case.get("prompt_style", "baseline"),
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                    ]
                )


def coordinate(args, cases):
    import base64
    import shutil

    from filelock import FileLock, Timeout
    from PIL import Image, ImageOps

    sys.path.insert(0, str(PROJECT / "backend"))
    from app.services.images import input as image_input, klein_image

    candidates = list((PROJECT / "data/image-generation").glob("*/apple/klein-model"))
    model = (
        args.model_root.expanduser().resolve()
        if args.model_root
        else (candidates[0] if len(candidates) == 1 else None)
    )
    if model is None or not (model / "installed.json").is_file():
        raise ValueError(
            "Prepare Klein in Studio first, or pass --model-root pointing to the managed klein-model folder."
        )
    python = model.parent / "mlx/bin/python"
    if not python.is_file():
        raise ValueError("The existing MLX Python runtime is missing.")
    manifest = json.loads((model / "installed.json").read_text())
    if manifest.get("source_sha256") != klein_image.SOURCE_SHA:
        raise ValueError("Unexpected Klein model revision.")
    sources = {
        name: getattr(args, name).expanduser().resolve()
        for name in ("scene", "woman", "bottle")
    }
    if any(
        not path.is_file() or path.stat().st_size > 20 * 1024**2
        for path in sources.values()
    ):
        raise ValueError(
            "The three reference files must exist and be under 20 MiB. Supply --scene, --woman and --bottle if the saved validation references are missing."
        )
    if (
        args.bottle != FIXTURES / "reference-3.png"
        and not args.bottle_box
        and any("bottle-crop" in case["references"] for case in cases)
    ):
        raise ValueError(
            "For a custom bottle reference, supply --bottle-box left,top,right,bottom (0–1, after EXIF orientation)."
        )
    output = (
        args.output.expanduser().resolve()
        if args.output
        else PROJECT
        / "data/model-tests/klein-reference-adherence/results"
        / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    )
    if output.is_relative_to(model) or model.is_relative_to(output):
        raise ValueError(
            "Keep experiment results separate from the installed model directory."
        )
    if (
        output.exists()
        and any(output.iterdir())
        and not (output / "plan.json").is_file()
    ):
        raise ValueError(
            "Choose an empty output folder or an existing experiment folder with plan.json."
        )
    output.mkdir(parents=True, exist_ok=True)
    originals = output / "sources"
    originals.mkdir(exist_ok=True)
    code = {
        str(path.relative_to(PROJECT)): sha(path)
        for path in (
            Path(__file__).resolve(),
            SUITE,
            ORDER_SUITE,
            PROJECT / "backend/app/services/images/klein_image.py",
            PROJECT / "backend/app/services/images/klein_image_worker.py",
            PROJECT / "backend/app/services/images/input.py",
        )
    }
    site_packages = list(python.parent.parent.glob("lib/python*/site-packages"))
    if len(site_packages) != 1:
        raise ValueError("Cannot identify the existing MLX packages directory.")
    native_sources = [
        site_packages[0] / "mflux/models/flux2/variants/edit" / name
        for name in ("flux2_klein_edit.py", "flux2_klein_edit_helpers.py")
    ]
    code.update({"mflux/" + path.name: sha(path) for path in native_sources})
    source_hashes = {role: sha(path) for role, path in sources.items()}
    box = args.bottle_box or [0.32, 0.15, 0.68, 0.85]
    identity = {
        "size": args.size,
        "steps": args.steps,
        "seed": args.seed,
        "study": args.study,
        "seeds": args.seeds
        if args.seeds is not None
        else ([42, 123, 2026] if args.study == "order-prompt" else [args.seed]),
        "source_hashes": source_hashes,
        "bottle_box": box,
        "code_sha256": code,
        "model_source_sha256": manifest["source_sha256"],
        "model_manifest_sha256": sha(model / "installed.json"),
    }
    plan_file = output / "plan.json"
    if plan_file.exists() and json.loads(plan_file.read_text())["identity"] != identity:
        raise ValueError(
            "This output folder has different inputs, settings, model or code. Choose a new --output folder."
        )
    write_json(
        plan_file,
        {
            "identity": identity,
            "cases": suite_cases(study=args.study, seeds=args.seeds),
            "normalization": "Production normalization: white composite, own aspect ratio, max 512px side, 16px grid. Crop enlarged to max 512px side before normalization.",
            "comparison_scope": "The native loop uses the same checkpoint importer. No independent backend/importer comparison.",
        },
    )
    for role, path in sources.items():
        destination = originals / (role + "-uploaded" + path.suffix.lower())
        if path != destination:
            shutil.copyfile(path, destination)
    canonical = {
        role: image_input.prepare(base64.b64encode(path.read_bytes()).decode())
        for role, path in sources.items()
    }
    with Image.open(io.BytesIO(canonical["bottle"])) as picture:
        bounds = (
            int(picture.width * box[0]),
            int(picture.height * box[1]),
            int(picture.width * box[2]),
            int(picture.height * box[3]),
        )
        if bounds[2] - bounds[0] < 16 or bounds[3] - bounds[1] < 16:
            raise ValueError("Bottle crop must be at least 16px on each side.")
        crop = ImageOps.contain(
            picture.crop(bounds), (512, 512), Image.Resampling.LANCZOS
        )
        canonical["bottle-crop"] = image_input._png(crop)
    for role, data in canonical.items():
        (originals / (role + ".png")).write_bytes(data)
    statuses, failures = {}, []
    print(
        f"Experiment: {output}\n{len(cases)} cases; {args.size}×{args.size}, {args.steps} steps, seeds {list(dict.fromkeys(case.get('seed', args.seed) for case in cases))}. No upscaling or downloads.\nDo not start another image/model task while this runs.",
        flush=True,
    )
    lock = FileLock(model.parents[2] / ".worker.lock")
    try:
        lock.acquire(timeout=0)
    except Timeout:
        raise ValueError(
            "The image worker is busy. Wait for the app's image task to finish, then rerun."
        ) from None
    try:
        for case in cases:
            folder = output / case["id"]
            folder.mkdir(exist_ok=True)
            normalized = klein_image.normalize_references(
                [
                    base64.b64encode(canonical[role]).decode()
                    for role in case["references"]
                ]
            )
            request = {
                "operation": "generate",
                "engine": case.get("engine", "production"),
                "model_root": str(model),
                "references": [
                    str(folder / f"reference-{index + 1}.png")
                    for index in range(len(normalized))
                ],
                "output": str(folder / "image.png"),
                "prompt": case["prompt"],
                "seed": case.get("seed", args.seed),
                "width": args.size,
                "height": args.size,
                "steps": args.steps,
            }
            request["fingerprint"] = fingerprint(
                {
                    "identity": identity,
                    "case": case,
                    "reference_sha256": [
                        hashlib.sha256(data).hexdigest() for data in normalized
                    ],
                }
            )
            for index, data in enumerate(normalized):
                (folder / f"reference-{index + 1}.png").write_bytes(data)
            try:
                report_path = folder / "report.json"
                if report_path.is_file() and (folder / "image.png").is_file():
                    report = json.loads(report_path.read_text())
                    if report.get("fingerprint") != request[
                        "fingerprint"
                    ] or report.get("image_sha256") != sha(folder / "image.png"):
                        raise ValueError(
                            "Existing output differs from this request; use a new output folder."
                        )
                    if not report.get("technical_checks_passed"):
                        report = run_worker(python, request, args.timeout)
                else:
                    report = run_worker(python, request, args.timeout)
                statuses[case["id"]] = (
                    f"Technical checks passed · {report['seconds']:.1f}s · quality needs visual review"
                )
                print(f"{case['id']}: {statuses[case['id']]}", flush=True)
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
                statuses[case["id"]] = "FAILED: " + str(exc)
                failures.append(case["id"])
                print(statuses[case["id"]], flush=True)
            gallery(output, cases, statuses)
        compare_loops(output)
    finally:
        lock.release()
        gallery(output, cases, statuses)
        print(
            f"Gallery: {output / 'index.html'}\nResume with the same command plus --output {output}",
            flush=True,
        )
    if failures:
        raise RuntimeError(
            "Cases failed: "
            + ", ".join(failures)
            + ". Completed results have been kept."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study",
        choices=("baseline", "order-prompt"),
        default="baseline",
        help="baseline: original six cases; order-prompt: four conditions × three seeds.",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        help="order-prompt seeds (default: 42 123 2026). Overrides --seed for that study.",
    )
    parser.add_argument("--scene", type=Path, default=FIXTURES / "reference-1.png")
    parser.add_argument("--woman", type=Path, default=FIXTURES / "reference-2.png")
    parser.add_argument("--bottle", type=Path, default=FIXTURES / "reference-3.png")
    parser.add_argument(
        "--bottle-box",
        type=reference_box,
        help="Bottle crop as left,top,right,bottom fractions of the EXIF-oriented source; defaults to the saved validation bottle's bounds.",
    )
    parser.add_argument("--model-root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--size", type=int, choices=(256, 384, 512, 768), default=768)
    parser.add_argument("--steps", type=int, choices=range(1, 21), default=4)
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Baseline seed. The order-prompt study uses --seeds.",
    )
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per case.")
    parser.add_argument("--only", nargs="+", help="Case IDs from --dry-run.")
    parser.add_argument("--dry-run", "--list", action="store_true")
    parser.add_argument("--coordinator", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.worker:
            inference(json.loads(args.worker.read_text()))
            return
        if not 0 <= args.seed < 2**32 or args.timeout < 1:
            raise ValueError("Choose a 32-bit seed and positive timeout.")
        cases = suite_cases(args.only, study=args.study, seeds=args.seeds)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "study": args.study,
                        "size": args.size,
                        "steps": args.steps,
                        "seed": args.seed,
                        "seeds": list(
                            dict.fromkeys(case.get("seed", args.seed) for case in cases)
                        ),
                        "sources": {
                            name: str(getattr(args, name))
                            for name in ("scene", "woman", "bottle")
                        },
                        "cases": cases,
                    },
                    indent=2,
                )
            )
            return
        if not args.coordinator:
            runtimes = list((PROJECT / "data/native/envs").glob("*/backend/bin/python"))
            if len(runtimes) != 1:
                raise ValueError(
                    "Run with the native backend Python and --coordinator, or install the native runtime first."
                )
            os.execv(
                str(runtimes[0]),
                [
                    str(runtimes[0]),
                    "-B",
                    "-I",
                    str(Path(__file__).resolve()),
                    *sys.argv[1:],
                    "--coordinator",
                ],
            )
        coordinate(args, cases)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Experiment stopped: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print(
            "Interrupted; completed images and gallery were kept. Resume with the printed --output path.",
            file=sys.stderr,
        )
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()

"""Validate the real local Apple inpainting pipeline and retain review artifacts.

No installation, downloads or chat/history writes. Reads installed managed models.
Run from any Python: inference re-executes in the existing native backend runtime.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while chunk := f.read(4 * 1024**2):
            h.update(chunk)
    return h.hexdigest()


async def generate(args, plan, output):
    import asyncio
    import base64
    import shutil

    sys.path.insert(0, str(PROJECT / "backend"))
    from app.services.images import apple_image, input as image_input

    if not apple_image.installed():
        raise ValueError(
            "Install/repair Image Generation in the app first; this validator never downloads models."
        )
    source_encoded = base64.b64encode(args.source.read_bytes()).decode()
    source_original = image_input.prepare(source_encoded)
    source = image_input.prepare(source_encoded, (args.size, args.size))
    mask = image_input.prepare_mask(
        base64.b64encode(args.mask.read_bytes()).decode(), source_original, (args.size, args.size)
    )
    (output / "source.png").write_bytes(source)
    (output / "mask.png").write_bytes(mask)
    source_encoded = base64.b64encode(source).decode()
    mask_encoded = base64.b64encode(mask).decode()
    original_stage = apple_image._stage

    async def stage(runtime, payload, timeout):
        if payload["operation"] == "blend_inpaint":
            payload = {**payload, "report": str(output / "blend-report.json")}
        async for event in original_stage(runtime, payload, timeout):
            yield event
        if payload["operation"] == "generate":
            shutil.copyfile(payload["output"], output / "raw.png")
        if payload["operation"] == "segment_inpaint":
            shutil.copyfile(payload["output"], output / "foreground.png")

    apple_image._stage = stage
    started = time.monotonic()
    final = None
    try:
        async for event in apple_image.local_events(
            "generate",
            apple_image.MODEL,
            prompt=plan["prompt"],
            seed=args.seed,
            profile=args.profile,
            image=source_encoded,
            mask=mask_encoded,
            strength=args.strength,
            options={"width": args.size, "height": args.size, "steps": 8, "upscaler": "none"},
            timeout=args.timeout,
        ):
            if event["event"] == "done":
                final = event
            else:
                print(json.dumps(event), flush=True)
    finally:
        apple_image._stage = original_stage
    if final is None:
        raise RuntimeError("Worker returned no image.")
    data = base64.b64decode(final["original_data"], validate=True)
    await asyncio.to_thread(
        image_input.verify_preserved, source_encoded, mask_encoded, data, (args.size, args.size)
    )
    (output / "image.png").write_bytes(data)
    (output / "report.json").write_text(
        json.dumps(
            {
                "settings": plan,
                "seconds": time.monotonic() - started,
                "outside_changed_pixels": 0,
                "image_sha256": digest(output / "image.png"),
                "blending": json.loads((output / "blend-report.json").read_text()),
            },
            indent=2,
        )
    )
    import html

    (output / "index.html").write_text(
        '<!doctype html><meta name="viewport" content="width=device-width"><style>body{background:#111;color:#eee;font:16px system-ui}img{width:45%;max-width:768px}a{color:#9cf}</style><h1>Production inpainting validation</h1><p>'
        + html.escape(plan["prompt"])
        + '</p><h2>Source / final original</h2><a href="source.png"><img src="source.png"></a><a href="image.png"><img src="image.png"></a><h2>Allowed edit region / protected generated foreground</h2><img src="mask.png"><img src="foreground.png"><p><a href="raw.png">Raw prediction before compositing</a> · <a href="report.json">Preservation, timing and solver report</a></p>'
    )
    if not (output / "review.csv").exists():
        (output / "review.csv").write_text(
            "instruction_fidelity_0_5,object_completeness_0_5,seam_0_5,colour_0_5,notes\n,,,,\n"
        )
    print(f"Gallery: {output / 'index.html'}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--mask", type=Path, required=True)
    parser.add_argument("--prompt-file", type=Path, required=True)
    parser.add_argument("--size", type=int, choices=(256, 384, 512, 768), default=512)
    parser.add_argument("--strength", type=float, default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--profile", choices=("apple_medium", "apple_large", "apple_xlarge"), default="apple_medium"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if (
            not 0.1 <= args.strength <= 1
            or int(8 * args.strength) < 1
            or not 0 <= args.seed < 2**32
            or args.timeout < 1
        ):
            raise ValueError(
                "Choose valid strength, seed and timeout; eight-step editing needs at least one step."
            )
        args.source = args.source.expanduser().resolve()
        args.mask = args.mask.expanduser().resolve()
        if any(
            not p.is_file() or p.stat().st_size > 20 * 1024**2 for p in (args.source, args.mask)
        ):
            raise ValueError("Choose existing source/mask files under 20MiB.")
        prompt = args.prompt_file.expanduser().read_text().strip()
        if not 1 <= len(prompt) <= 4000:
            raise ValueError("Use a prompt of 1–4000 characters.")
        plan = {
            "prompt": prompt,
            "size": args.size,
            "strength": args.strength,
            "steps": 8,
            "seed": args.seed,
            "profile": args.profile,
            "source_sha256": digest(args.source),
            "mask_sha256": digest(args.mask),
            "code_sha256": {
                p.name: digest(p)
                for p in [
                    Path(__file__),
                    *[
                        PROJECT / "backend/app/services/images" / n
                        for n in (
                            "apple_image.py",
                            "apple_image_worker.py",
                            "apple_inpaint_worker.py",
                            "segmentation_worker.py",
                            "blending_worker.py",
                        )
                    ],
                ]
            },
        }
        if args.dry_run:
            print(json.dumps(plan, indent=2))
            return
        if not args.worker:
            choices = list((PROJECT / "data/native/envs").glob("*/backend/bin/python"))
            if len(choices) != 1:
                raise ValueError("Select the project native backend Python and pass --worker.")
            raise SystemExit(
                subprocess.run(
                    [
                        str(choices[0]),
                        "-B",
                        "-I",
                        str(Path(__file__).resolve()),
                        *sys.argv[1:],
                        "--worker",
                    ],
                    check=False,
                ).returncode
            )
        output = (
            (
                args.output
                or PROJECT
                / "data/model-tests/inpainting-validation/results"
                / time.strftime("%Y%m%d-%H%M%S")
            )
            .expanduser()
            .resolve()
        )
        if args.source.is_relative_to(output) or args.mask.is_relative_to(output):
            raise ValueError("Output must be separate from input files and their parents.")
        manifest = output / "comparison.json"
        if output.exists() and any(output.iterdir()):
            if not manifest.is_file() or json.loads(manifest.read_text()) != plan:
                raise ValueError("Output occupied or settings/code changed; choose another folder.")
            if (output / "report.json").is_file() and (output / "image.png").is_file():
                print(f"Already completed: {output / 'index.html'}")
                return
        output.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps(plan, indent=2))
        import asyncio

        asyncio.run(generate(args, plan, output))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

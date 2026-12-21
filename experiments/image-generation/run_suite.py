#!/usr/bin/env python3
"""Run JSON image-quality suites through isolated Diffusers or MLX benchmarks.

Use --list to inspect prompts/seeds without creating files or loading models.
"""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent


def load_helper(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_suite(value):
    path = Path(value).expanduser()
    if not path.is_file():
        path = HERE / "suites" / (value + ".json")
    raw = json.loads(path.read_text())
    cases = raw.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Suite must contain a nonempty cases list.")
    seen = set()
    for case in cases:
        ident = case.get("id", "")
        if (
            not isinstance(ident, str)
            or not re.fullmatch(r"[a-z0-9_-]{1,64}", ident)
            or ident in seen
        ):
            raise ValueError(
                "Case IDs must be unique lowercase letters, digits, hyphens or underscores."
            )
        seen.add(ident)
        for key in ("title", "prompt", "criteria"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"Case needs a nonempty {key}.")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("mlx", "diffusers"), default="mlx")
    parser.add_argument("--suite", default="styles", help="Built-in suite name or JSON file")
    parser.add_argument("--only", nargs="+", help="Select case IDs")
    seed_options = parser.add_mutually_exclusive_group()
    seed_options.add_argument("--seed", type=int)
    seed_options.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--size", type=int, choices=(256, 512, 768, 1024))
    parser.add_argument("--steps", type=int, choices=range(1, 51), default=9, metavar="1-50")
    parser.add_argument(
        "--bundle", type=Path, default=PROJECT / "data/model-tests/z-image-turbo-nsfw-v2-q8"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Reuse a completed/interrupted matching suite directory to resume",
    )
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    try:
        suite = read_suite(args.suite)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    ids = {c["id"] for c in suite["cases"]}
    if args.only and set(args.only) - ids:
        parser.error("Unknown case IDs: " + ", ".join(sorted(set(args.only) - ids)))
    selected = [c for c in suite["cases"] if not args.only or c["id"] in args.only]
    seeds = args.seeds or (
        [args.seed] if args.seed is not None else suite.get("default_seeds", [42])
    )
    if (
        not seeds
        or len(set(seeds)) != len(seeds)
        or any(type(seed) is not int or not 0 <= seed < 2**63 for seed in seeds)
    ):
        parser.error("Seeds must be unique integers between 0 and 2**63 - 1.")
    args.seed = seeds[0]
    args.size = args.size or suite.get("default_size", 768 if args.engine == "mlx" else 512)
    if args.size not in (256, 512, 768, 1024):
        parser.error("Unsupported suite size.")
    suffix = len(seeds) > 1 or suite.get("name") == "figure_studies"
    cases = [
        {
            **case,
            "id": f"{case['id']}-seed-{seed}" if suffix else case["id"],
            "title": f"{case['title']} — seed {seed}" if suffix else case["title"],
            "seed": seed,
        }
        for case in selected
        for seed in seeds
    ]
    if args.list:
        print(
            f"{args.engine}: {len(cases)} images at {args.size}×{args.size}, {args.steps} steps. Seeds: {seeds}\n"
        )
        for case in cases:
            print(f"{case['id']}: {case['title']}\n{case['prompt']}\nInspect: {case['criteria']}\n")
        return 0
    args.bundle = args.bundle.expanduser().resolve()
    results = (
        args.bundle.parent / "mflux-z-image/results"
        if args.engine == "mlx"
        else args.bundle / "results"
    )
    # The filesystem prefix is fixed; a user-supplied suite name never becomes a path.
    args.output = (
        (args.output or results / time.strftime("suite-%Y%m%d-%H%M%S")).expanduser().resolve()
    )
    args.output.mkdir(parents=True, exist_ok=True)
    if suffix:
        load_helper("_reviews").score_templates(
            args.output,
            [(c["id"], c["title"], c["prompt"], c["criteria"]) for c in cases],
            [(c["id"], c["title"], c["prompt"], c["criteria"]) for c in selected],
            seeds,
            image_prefix="images/" if args.engine == "mlx" else "",
        )
    if args.engine == "diffusers":
        args.case_seeds = {c["id"]: c["seed"] for c in cases} if suffix else {}
        args.title = "Z-Image Q8 + Quanto INT8 quality suite"
        return load_helper("_suite").run_suite(
            args, [(c["id"], c["title"], c["prompt"], c["criteria"]) for c in cases]
        )
    payload = args.output / "selected-cases.json"
    payload.write_text(json.dumps(cases, indent=2) + "\n")
    command = [
        sys.executable,
        str(HERE / "_mlx_suite.py"),
        "--cases-file",
        str(payload),
        "--bundle",
        str(args.bundle),
        "--output",
        str(args.output),
        "--size",
        str(args.size),
        "--steps",
        str(args.steps),
        "--seed",
        str(args.seed),
    ]
    child = subprocess.Popen(command, start_new_session=True)
    try:
        return child.wait()
    except BaseException:
        load_helper("_suite").stop_process_group(child)
        raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped. Resume using the same --output and settings.", file=sys.stderr)
        sys.exit(130)

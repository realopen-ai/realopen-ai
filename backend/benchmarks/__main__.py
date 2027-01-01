"""Command line: ``python -m benchmarks list``, ``run`` and ``rescore``."""

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from benchmarks import environment
from benchmarks.cases import dataset_hash, fingerprint, load_cases


def parse(argv=None):
    parser = argparse.ArgumentParser(prog="python -m benchmarks", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the available cases")
    run = commands.add_parser("run", help="run cases against a local model")
    run.add_argument("--model", default="default", help="Ollama model ID or profile role")
    run.add_argument("--profile", help="hardware profile (default: from the root .env)")
    run.add_argument("--case", action="append", help="case ID; repeatable")
    run.add_argument("--category", action="append", help="category; repeatable")
    run.add_argument("--repeat", type=int, default=3, help="runs per case (default: 3)")
    run.add_argument("--seed", type=int, default=0, help="seed of the first repeat")
    run.add_argument(
        "--think", action=argparse.BooleanOptionalAction, help="force thinking on or off"
    )
    run.add_argument(
        "--keywords", action="store_true", help="choose tools by keywords instead of by meaning"
    )
    run.add_argument(
        "--no-planner", action="store_true", help="do not plan requests for several things"
    )
    run.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    again = commands.add_parser("rescore", help="apply the current checks to a saved run")
    again.add_argument("directory", type=Path, help="a directory in benchmarks/results")
    args = parser.parse_args(argv)
    if args.command == "run" and args.repeat < 1:
        parser.error("--repeat must be at least 1")
    return args


def select(cases, ids, categories):
    for wanted, known, kind in (
        (ids, {c.id for c in cases}, "case"),
        (categories, {c.category for c in cases}, "category"),
    ):
        if unknown := set(wanted or ()) - known:
            raise SystemExit(f"Unknown {kind}: {', '.join(sorted(unknown))}")
    return [
        c
        for c in cases
        if (not ids or c.id in ids) and (not categories or c.category in categories)
    ]


def rescore_saved(directory, cases):
    """Update a report in place, without a model. Traces are the source of truth."""
    from benchmarks.evaluator import EVALUATOR_VERSION, rescore
    from benchmarks.report import render, summarize

    path = directory / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    traces = {}
    # A run that crosses midnight UTC has more than one file.
    for file in sorted((directory / "traces").glob("*.jsonl")):
        for line in file.read_text(encoding="utf-8").splitlines():
            trace = json.loads(line)
            traces[trace["trace_id"]] = trace
    report["runs"] = rescore(report, traces, cases)
    report["summary"] = summarize(report["runs"])
    used = {run["case"] for run in report["runs"]}
    report["versions"].update(
        evaluator=EVALUATOR_VERSION, cases=dataset_hash([c for c in cases if c.id in used])
    )
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(render(report))


async def benchmark(args, cases):
    # Imported here: the environment must be prepared before the app loads.
    from app.agent.bootstrap import register_tools
    from app.agent import tool_meaning
    from app.agent.base import get_tool_registry
    from app.config import settings
    from app.services.agent_runtime import settings as agent_settings
    from app.services.inference import providers
    from app.services.retrieval import embeddings
    from benchmarks.evaluator import EVALUATOR_VERSION
    from benchmarks.report import render, summarize
    from benchmarks.runner import run_suite, warm_up

    # The app configures INFO logging on import, which buries the progress lines.
    logging.getLogger().setLevel(logging.WARNING)
    register_tools()
    model = settings.resolve_model(args.model)
    installed = {item["id"]: item for item in await providers._fetch_ollama_tags(force=True)}
    if not installed:
        raise SystemExit(f"Ollama has no models or is not reachable at {args.ollama_url}")
    if model not in installed:
        raise SystemExit(f"{model} is not installed. Run: ollama pull {model}")

    settings.AGENT_TOOLS_BY_MEANING = not args.keywords
    settings.AGENT_PLANNER = not args.no_planner
    if settings.AGENT_TOOLS_BY_MEANING:
        # The app does this in the background; here the first case would miss it.
        embedder = embeddings.get_embedding_model()
        await tool_meaning._prepare(embedder)
        if tool_meaning._examples(embedder) is None:
            raise SystemExit(f"{embedder} did not answer. Install it, or pass --keywords")

    started = datetime.now(UTC)
    directory = (
        environment.RESULTS / f"{started:%Y%m%d-%H%M%S}-{model.replace('/', '_').replace(':', '-')}"
    )
    directory.mkdir(parents=True)
    print(f"Loading {model}…", flush=True)
    await warm_up(model)

    def progress(done, total, run):
        print(
            f"[{done}/{total}] {run['status']:<8} {run['case']} ({run['seconds']:.0f}s)", flush=True
        )

    runs = await run_suite(
        cases,
        model,
        directory / "traces",
        repeat=args.repeat,
        seed=args.seed,
        think=args.think,
        progress=progress,
    )
    schemas = {t.name: [t.description, t.get_parameters()] for t in get_tool_registry().all_tools()}
    report = {
        "started_at": started.isoformat(),
        "model": model,
        "profile": settings.HARDWARE_PROFILE,
        "think": args.think,
        "repeat": args.repeat,
        "seed": args.seed,
        "agent": {
            **agent_settings.effective().model_dump(),
            "max_rounds": settings.AGENT_MAX_ROUNDS,
            "tools_by_meaning": settings.AGENT_TOOLS_BY_MEANING,
            "planner": settings.AGENT_PLANNER,
        },
        "versions": {
            "evaluator": EVALUATOR_VERSION,
            "cases": dataset_hash(cases),
            "tools": fingerprint(schemas),
        },
        "summary": summarize(runs),
        "runs": runs,
    }
    path = directory / "report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(render(report))
    print(f"\nReport: {path}")
    return 1 if report["summary"]["errors"] else 0


def main(argv=None):
    args = parse(argv)
    cases = load_cases()
    if args.command == "list":
        for case in cases:
            print(f"{case.category:<18} {case.id:<28} {case.name}")
        return 0
    if args.command == "rescore":
        try:
            rescore_saved(args.directory, cases)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Cannot rescore: {exc}") from exc
        return 0
    cases = select(cases, args.case, args.category)
    if not cases:
        raise SystemExit("No cases match")
    profile = args.profile or environment.configured_profile()
    if not profile:
        raise SystemExit("No hardware profile found. Pass --profile, for example apple_medium")
    with tempfile.TemporaryDirectory(prefix="realopen-benchmark-") as scratch:
        environment.prepare(profile, args.ollama_url, Path(scratch))
        return asyncio.run(benchmark(args, cases))


if __name__ == "__main__":
    sys.exit(main())

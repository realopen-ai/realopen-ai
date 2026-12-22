"""Aggregate metrics with explicit denominators."""

from statistics import median

# A metric counts only the runs where it applies.
METRICS = {
    "tool_selection": "selection",
    "correct_arguments": "arguments",
    "tool_order": "order",
    "no_repeated_calls": "repeats",
    "deck_content": "deck",
}


def ratio(values):
    values = list(values)
    return {
        "passed": sum(values),
        "total": len(values),
        "rate": round(sum(values) / len(values), 3) if values else None,
    }


def summarize(runs):
    # Infrastructure errors say nothing about the model, so never score them.
    scored = [run for run in runs if run["status"] != "error"]
    metrics = {"task_success": ratio(run["status"] == "passed" for run in scored)}
    for name, kind in METRICS.items():
        metrics[name] = ratio(
            all(c["passed"] for c in run["checks"] if c["kind"] == kind)
            for run in scored
            if any(c["kind"] == kind for c in run["checks"])
        )
    metrics["first_call_valid"] = ratio(
        run["first_call_valid"] for run in scored if run["first_call_valid"] is not None
    )
    metrics["timeouts"] = ratio(run["status"] == "timeout" for run in scored)
    finished = [run for run in scored if run["status"] != "timeout"]
    return {
        "runs": len(runs),
        "errors": len(runs) - len(scored),
        "metrics": metrics,
        "efficiency": {
            "median_rounds": median([r["rounds"] for r in finished]) if finished else None,
            "median_seconds": (
                round(median([r["seconds"] for r in finished]), 1) if finished else None
            ),
        },
    }


def render(report):
    summary = report["summary"]
    lines = [f"\n{report['model']} · {report['profile']} · {summary['runs']} runs"]
    by_case = {}
    for run in report["runs"]:
        by_case.setdefault(run["case"], []).append(run)
    for ident, runs in by_case.items():
        passed = sum(run["status"] == "passed" for run in runs)
        seconds = median([run["seconds"] for run in runs])
        lines.append(f"  {passed}/{len(runs)}  {ident:<28} {seconds:6.1f}s")
        failures = {}
        for run in runs:
            if run.get("error"):
                failures[run["error"]] = failures.get(run["error"], 0) + 1
            for check in run["checks"]:
                if not check["passed"]:
                    text = f"{check['name']} ({check['detail'][:100]})"
                    failures[text] = failures.get(text, 0) + 1
        lines += [f"         {count}× {text}" for text, count in failures.items()]
    lines.append("")
    for name, value in summary["metrics"].items():
        rate = "n/a" if value["rate"] is None else f"{value['rate']:.0%}"
        lines.append(
            f"  {name.replace('_', ' '):<20} {rate:>5}  ({value['passed']}/{value['total']})"
        )
    for name, value in summary["efficiency"].items():
        lines.append(f"  {name.replace('_', ' '):<20} {value}")
    if summary["errors"]:
        lines.append(f"  {summary['errors']} runs hit infrastructure errors and were not scored")
    return "\n".join(lines)

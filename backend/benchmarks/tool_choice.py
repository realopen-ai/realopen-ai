"""Compares the tools offered by keywords and by meaning.

    python -m benchmarks.tool_choice

Needs a running Ollama with the embedding model, and no chat model. The requests
are in tool_requests.json: any_of counts when one of the tools is offered, all_of
when all are, and an empty list when none is. The agent can load missing tools
later by saying what it needs; tool_needs.json checks which tool it then gets.
"""

import asyncio
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

from app.agent import routing, tool_meaning
from app.agent.base import get_tool_registry
from app.agent.bootstrap import register_tools
from app.agent.tools import config_store
from app.config import settings
from app.services.retrieval import embeddings

REQUESTS = Path(__file__).with_name("tool_requests.json")
NEEDS = Path(__file__).with_name("tool_needs.json")


def is_right(request, offered):
    needed = set(request.get("any_of") or request.get("all_of") or ())
    if not needed:
        return not offered
    return bool(needed & offered) if "any_of" in request else needed <= offered


async def main():
    register_tools()
    registry, configs = get_tool_registry(), config_store.get_all_tool_configs()
    limit = settings.AGENT_TOOL_ROUTING_MAX_TOOLS
    model = embeddings.get_embedding_model()
    await tool_meaning._prepare(model)
    if tool_meaning._examples(model) is None:
        raise SystemExit(f"{model} did not answer. Is Ollama running?")
    results, missed, times = defaultdict(lambda: defaultdict(list)), [], []
    for request in json.loads(REQUESTS.read_text(encoding="utf-8")):
        message = request["message"]
        started = time.perf_counter()
        meaning = await tool_meaning.choose(message, "", registry, configs, limit=limit)
        times.append(time.perf_counter() - started)
        words = routing.select_tools(message, registry, configs, limit=limit)
        for way, offered in (("keywords", words), ("meaning", meaning)):
            if offered is None:
                raise SystemExit(f"No answer in time for: {message}")
            offered = offered - {"discover_tools"}
            right = is_right(request, offered)
            results[way][request["group"]].append((right, len(offered)))
            if way == "meaning" and not right:
                missed.append(f"  {message} -> {', '.join(sorted(offered)) or 'none'}")
    for way, groups in results.items():
        rows = [row for group in groups.values() for row in group]
        print(
            f"{way}: {sum(r for r, _ in rows)}/{len(rows)} right, "
            f"{statistics.mean(n for _, n in rows):.2f} tools for each message"
        )
        for group, rows in groups.items():
            print(f"  {group}: {sum(r for r, _ in rows)}/{len(rows)}")
    print(
        f"Median {statistics.median(times) * 1000:.0f} ms. Not right by meaning:", *missed, sep="\n"
    )

    tools = routing.enabled_tools(registry, configs)
    for internal in ("discover_tools", "read_tool_result"):
        tools.pop(internal, None)
    needs = json.loads(NEEDS.read_text(encoding="utf-8"))
    found = [(item, await tool_meaning.find(item["need"], tools)) for item in needs]
    print(f"Needs: {sum(tool == item['tool'] for item, tool in found)}/{len(needs)} right")
    for item, tool in found:
        if tool != item["tool"]:
            print(f"  {item['need']} -> {tool or 'none'}, not {item['tool'] or 'none'}")


if __name__ == "__main__":
    asyncio.run(main())

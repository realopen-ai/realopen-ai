"""Compares ways to decide whether a request needs a plan.

    python -m benchmarks.plan_choice [--model qwen3.5:4b-mlx]

- length: long enough, and at least one tool is offered (what planner.py does)
- meaning: closer to examples of requests for several things than to the examples
  of single requests, with the embedding model
- model: one word from the chat model; only with --model

The requests are in plan_requests.json: "several" need a plan, "one" and "none"
do not, although most are long and name several subjects.
"""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import numpy as np

from app.agent import planner, tool_meaning
from app.agent.base import get_tool_registry
from app.agent.bootstrap import register_tools
from app.agent.tool_examples import EXAMPLES, NO_TOOL
from app.agent.tools import config_store
from app.config import settings
from app.services.inference import providers
from app.services.retrieval import embeddings

REQUESTS = Path(__file__).with_name("plan_requests.json")
QUESTION = (
    "Does the user's message ask for several separate results that need different "
    "tools, such as a web search and a quiz, or a report and slides? One result about "
    "several subjects is not several results. Answer yes or no."
)
MARGINS = (-0.06, -0.04, -0.02, 0.0, 0.02, 0.04, 0.06)


async def vectors(texts):
    found = []
    for start in range(0, len(texts), 32):
        part = await embeddings.embed_questions(texts[start : start + 32])
        if part is None:
            raise SystemExit("The embedding model did not answer. Is Ollama running?")
        found += part
    return tool_meaning._unit(found)


async def one_word(model, message):
    response = await providers.chat_once(
        model,
        [{"role": "system", "content": QUESTION}, {"role": "user", "content": message}],
        format={"type": "string", "enum": ["yes", "no"]},
        think=False,
        options={"temperature": 0, "num_predict": 5},
    )
    return "yes" in response["message"]["content"].lower()


def show(way, answers, kinds, note=""):
    counts = {
        kind: [answer == (kind == "several") for answer, k in zip(answers, kinds) if k == kind]
        for kind in dict.fromkeys(kinds)
    }
    print(f"{way:<16}", *(f"{kind} {sum(c)}/{len(c)}" for kind, c in counts.items()), note)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="also ask this chat model")
    model = parser.parse_args().model
    register_tools()
    data = json.loads(REQUESTS.read_text(encoding="utf-8"))
    kinds = [kind for kind in ("several", "one", "none") for _ in data[kind]]
    messages = [message for kind in ("several", "one", "none") for message in data[kind]]

    embedder = embeddings.get_embedding_model()
    await tool_meaning._prepare(embedder)
    registry, configs = get_tool_registry(), config_store.get_all_tool_configs()
    offered = []
    for message in messages:
        limit = settings.AGENT_TOOL_ROUTING_MAX_TOOLS
        tools = await tool_meaning.choose(message, "", registry, configs, limit=limit)
        if tools is None:
            raise SystemExit(f"No answer in time for: {message}")
        offered.append(bool(tools - {"discover_tools"}))
    print("Right answers for each kind of request")
    length = [o and planner.worth_planning(m) for o, m in zip(offered, messages)]
    show("length", length, kinds)

    single = await vectors([*NO_TOOL, *(text for texts in EXAMPLES.values() for text in texts)])
    several = await vectors(data["several_examples"])
    asked = await vectors(messages)

    def closest(examples):
        return np.sort(asked @ examples.T, axis=1)[:, -3:].mean(axis=1)

    difference = closest(several) - closest(single)
    for margin in MARGINS:
        answers = [o and d > margin for o, d in zip(offered, difference)]
        show(f"meaning {margin:+.2f}", answers, kinds)

    if model:
        await one_word(model, "Hello")  # loads the model
        answers, times = [], []
        for message in messages:
            started = time.perf_counter()
            answers.append(await one_word(model, message))
            times.append(time.perf_counter() - started)
        show("model", answers, kinds, f"median {statistics.median(times):.1f} s")


if __name__ == "__main__":
    asyncio.run(main())

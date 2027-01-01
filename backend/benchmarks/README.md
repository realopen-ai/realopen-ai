# Agent benchmarks

Runs the production agent loop against a local Ollama model and checks its tool use with deterministic rules. No model judges the results.

```sh
make benchmark                                      # every case, three runs each
make benchmark BENCHMARK_ARGS='--model qwen3.5:9b-mlx --repeat 1'
```

Or from `backend/`:

```sh
poetry run python -m benchmarks list
poetry run python -m benchmarks run --case quiz_numpy_ten --repeat 5
poetry run python -m benchmarks run --category recovery --no-think
```

Ollama must be running with the model installed. The hardware profile comes from the root `.env`, or `--profile`. Other `.env` settings, saved model choices, and Brain → Tools settings are ignored so results stay comparable. Close other heavy applications, and compare timings only between runs on the same machine.

## Isolation

- Tools keep their production names, schemas, and validation, but return canned results. `discover_tools` and `read_tool_result` run normally. Quiz and flashcard tools run their own validation; only the final save is stubbed. Presentations are really written by the model, so their content can be checked.
- The agent sees no memories, documents, projects, or skills. Opening a database connection marks the run as an error.
- Optional modules (image and video generation) are off.

## Results

Each run writes `report.json` and full [agent traces](../../docs/agent-traces.md) to `benchmarks/results/`, which Git ignores.

| Metric | Counts |
| --- | --- |
| Task success | Runs where every check passed |
| Tool selection | Runs that called the required tools and no unneeded ones |
| Correct arguments | Runs whose last successful call met the case's constraints |
| Tool order | Runs that completed the tools in the expected order |
| No repeated calls | Runs within the case's call limits; rejected calls do not count |
| Deck content | Presentations with the expected length, source facts, and layout variety |
| First call valid | Runs whose first attempted tool call was accepted without repair |
| Timeouts | Runs stopped at the case's time limit |

Each metric covers only the runs where it applies. Infrastructure errors, such as Ollama being unreachable, are reported but not scored. Running out of context is scored as a failure. Medians for rounds and time exclude timeouts.

After changing a check, apply it to a saved run without using the model:

```sh
poetry run python -m benchmarks rescore benchmarks/results/<run>
```

This updates `report.json` in place. If a case's message or canned results changed, run the case again instead.

Compare two reports only when their `versions` match. A seed is sent with every request, but it does not guarantee identical output, so prefer several repeats.

The benchmark does not check factual accuracy, the quality of real tools, or the coder agent.

## Which tools are offered

```sh
python -m benchmarks.tool_choice
```

This compares the tools that keywords and meaning offer for the requests in [tool_requests.json](tool_requests.json), in several languages. It needs only the embedding model. What is offered is a head start for the first step: the agent loads the other tools as it reaches them, which the `many_tools` cases check with a chat model (`--keywords` runs them the old way). To improve the choice, add requests to `app/agent/tool_examples.py`, but never the ones from this file.

## Which requests are planned

```sh
python -m benchmarks.plan_choice --model qwen3.5:4b-mlx
```

This compares ways to decide whether a request needs a list of steps, for the requests in [plan_requests.json](plan_requests.json). The `many_tools` cases check the steps themselves; `--no-planner` runs them without.

## Adding a case

Add an entry to a JSON file in `cases/`; the file name is its category. Unknown fields and tool names are rejected.

```json
{
  "id": "quiz_three",
  "name": "Three-question quiz",
  "message": "Create a quiz with 3 questions about the water cycle.",
  "expect": {
    "required_tools": ["create_quiz"],
    "allowed_tools": ["create_quiz"],
    "arguments": [{"tool": "create_quiz", "path": "questions", "check": "length", "value": 3}],
    "max_calls": {"create_quiz": 1}
  }
}
```

Use `tools` to script results in order, including failures; the last one repeats. Check behavior rather than exact wording. The available fields are defined in [cases.py](cases.py).

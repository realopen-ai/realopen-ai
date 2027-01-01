"""Splits a request for several things into steps, and keeps track of them.

A small model loses its own plan after a few steps, so the application keeps it:
a step is done when its tool has run, not when the model says so, and what is
left is shown again before every step. AGENT_PLANNER=false turns it off.
"""

import json
import logging
from dataclasses import dataclass, field

from app.prompts import format_prompt
from app.services.inference import providers

logger = logging.getLogger(__name__)

MAX_STEPS = 12
# Tools loaded together for the next steps: each change of the tools makes the
# model read the prompt again.
LOADED_TOGETHER = 3
# A request for two things takes some words in any language. This only decides
# whether to ask for a plan; on 276 example requests it never did for small talk.
_MIN_BYTES = 50
_MAX_CHARACTERS = 6000
_TIMEOUT_SECONDS = 60
_NOT_STEPS = {"discover_tools", "read_tool_result", "load_skill"}


@dataclass
class Step:
    task: str
    tool: str
    status: str = "to do"


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)

    @property
    def left(self) -> list[Step]:
        return [step for step in self.steps if step.status != "done"]

    @property
    def waiting(self) -> list[Step]:
        """Steps that never ran. One that failed had its turn: what it was for may
        have been found another way, and the answer should not wait for it."""
        return [step for step in self.steps if step.status == "to do"]

    def record(self, tool: str, success: bool) -> None:
        """Note the result of a tool on its first open step."""
        for step in self.left:
            if step.tool == tool:
                step.status = "done" if success else "failed"
                return

    def next_tools(self, available) -> list[str]:
        """Tools of the next steps, in order."""
        # Steps that failed come last: the others should not wait for them.
        steps = sorted(self.left, key=lambda step: step.status == "failed")
        return list(dict.fromkeys(step.tool for step in steps if step.tool in available))[
            :LOADED_TOGETHER
        ]

    def message(self) -> dict:
        # Numbered: with a plain list, a 4B model often ended its turn without a call.
        lines = [
            f"{number}. [{step.status}] {step.task} ({step.tool})"
            for number, step in enumerate(self.steps, 1)
        ]
        prompt = "agent_plan" if self.waiting else "agent_plan_done"
        return {
            "role": "user",
            "content": format_prompt(prompt, steps="\n".join(lines)),
            "metadata": {"agent_context": True, "agent_plan": True, "trusted": True},
        }


def worth_planning(message: str) -> bool:
    return len(message.strip().encode()) >= _MIN_BYTES


def _read(content: str, tools) -> Plan | None:
    try:
        # Some runtimes do not enforce the format: the model may add a code fence or
        # other text around it, or return the list of steps alone.
        start = min(content.index(sign) for sign in "{[" if sign in content)
        items, _ = json.JSONDecoder().raw_decode(content, start)
        if isinstance(items, dict):
            items = items["steps"]
        steps = [Step(" ".join(item["task"].split())[:200], item["tool"]) for item in items]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    unique = {(step.task.casefold(), step.tool): step for step in steps if step.tool in tools}
    # One step needs no list to keep, and an unknown tool means a guessed one.
    if len(unique) < 2 or any(step.tool not in tools for step in steps):
        return None
    return Plan(list(unique.values())[:MAX_STEPS])


async def make_plan(request: str, tools: dict, model: str) -> tuple[Plan | None, str]:
    """The steps of a request, and what the model answered, for the trace.

    No plan when the request is one step, or when the answer is not usable.
    """
    names = sorted(tools.keys() - _NOT_STEPS)
    if len(names) < 2:
        return None, ""
    listed = "\n".join(
        f"- {name}: {tools[name].description.splitlines()[0][:140]}" for name in names
    )
    schema = {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "maxItems": MAX_STEPS,
                "items": {
                    "type": "object",
                    "properties": {
                        "task": {"type": "string", "maxLength": 120},
                        "tool": {"type": "string", "enum": names},
                    },
                    "required": ["task", "tool"],
                },
            }
        },
        "required": ["steps"],
    }
    try:
        response = await providers.chat_once(
            model,
            [
                {"role": "system", "content": format_prompt("agent_planner", tools=listed)},
                {"role": "user", "content": request[:_MAX_CHARACTERS]},
            ],
            format="json" if providers.is_groq_model(model) else schema,
            think=False,
            timeout=_TIMEOUT_SECONDS,
            options={"temperature": 0, "num_predict": 700},
        )
    except Exception as error:
        logger.warning("No plan was made: %s", error)
        return None, f"{type(error).__name__}: {error}"
    answer = response.get("message", {}).get("content") or ""
    return _read(answer, names), answer

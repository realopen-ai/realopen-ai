"""Every prompt can be filled in with what its caller passes.

`format_prompt` reads a single brace as a placeholder: a JSON example in a
prompt has to double them, or the feature fails each time it is used.
"""

import ast
from pathlib import Path
from string import Formatter

import pytest

from app.prompts import load_prompt

APP = Path(__file__).resolve().parents[1] / "app"


def calls():
    found = {}
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "format_prompt":
                name = node.args[0]
                if isinstance(name, ast.Constant):
                    given = {word.arg for word in node.keywords}  # None stands for **values
                    found[f"{path.stem}:{node.lineno}:{name.value}"] = (name.value, given)
            # Guidance of a tool is filled in without values.
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                if getattr(node.targets[0], "id", None) == "guidance_prompt" and node.value.value:
                    found[f"{path.stem}:guidance"] = (node.value.value, set())
    return found


CALLS = calls()


@pytest.mark.parametrize("name, given", CALLS.values(), ids=CALLS)
def test_a_prompt_gets_all_its_values(name, given):
    fields = {field for _, field, _, _ in Formatter().parse(load_prompt(name)) if field is not None}
    assert all(field.isidentifier() for field in fields), fields
    if None not in given:
        assert fields <= given


def test_the_prompts_were_found():
    assert len(CALLS) > 30

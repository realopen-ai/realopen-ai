"""Benchmark case format and loading."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CASES = Path(__file__).resolve().parent / "cases"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchResult(Strict):
    title: str
    url: str
    snippet: str


class Response(Strict):
    """One canned tool result. The last response repeats for further calls."""

    output: str = ""
    success: bool = True
    results: list[SearchResult] | None = None  # use_websearch only
    artifact: dict[str, Any] | None = None  # Generated file metadata


class ArgumentCheck(Strict):
    """Constraint on the last successful call to a tool."""

    tool: str
    path: str
    check: Literal["equals", "contains", "length", "min_length"]
    value: Any


class AnswerCheck(Strict):
    contains: list[str] = []
    matches: str | None = None
    excludes: str | None = None  # Pattern for contradicting answers
    max_chars: int | None = None


class DeckCheck(Strict):
    """Constraints on the presentation the slide writer produced."""

    slides: int | None = None
    contains: list[str] = []  # Facts from the canned sources
    min_layouts: int = 1  # Distinct content layouts, not counting covers


class Expectations(Strict):
    required_tools: list[str] = []
    allowed_tools: list[str] | None = None  # None allows any tool
    order: list[str] = []
    arguments: list[ArgumentCheck] = []
    max_calls: dict[str, int] = {}
    max_rounds: int | None = None
    answer: AnswerCheck = AnswerCheck()
    deck: DeckCheck | None = None


class Case(Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    name: str
    category: str
    message: str
    history: list[dict[str, str]] = []
    tools: dict[str, list[Response]] = {}
    expect: Expectations
    timeout: float = Field(default=300, gt=0)

    @model_validator(mode="after")
    def check_references(self):
        expect = self.expect
        named = {*expect.order, *expect.max_calls, *(c.tool for c in expect.arguments)}
        if missing := named - set(expect.required_tools):
            raise ValueError(f"Add to required_tools: {sorted(missing)}")
        if expect.allowed_tools is not None and (
            extra := set(expect.required_tools) - set(expect.allowed_tools)
        ):
            raise ValueError(f"Required tools must be allowed: {sorted(extra)}")
        if any(not responses for responses in self.tools.values()):
            raise ValueError("Each mocked tool needs at least one response")
        return self


def load_cases(directory=CASES):
    cases = []
    for path in sorted(Path(directory).glob("*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            cases.append(Case.model_validate({"category": path.stem, **item}))
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Benchmark case IDs must be unique")
    return cases


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def dataset_hash(cases):
    return fingerprint([case.model_dump() for case in cases])

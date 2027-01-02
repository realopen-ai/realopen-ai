"""Tools of connected services, offered for one request at a time.

They are never registered with the application's own tools. What a service says
about its tools, and what a tool returns, was written by strangers: it is shown
as data, kept short, and every call needs the user's permission.
"""

import json
import logging
import re
import time
from collections import Counter

from app.agent import routing, tool_meaning
from app.agent.base import BaseTool, ToolCall, ToolRegistry, ToolResult, ToolType
from app.config import settings
from app.services.approvals import visible
from app.services.connections import client, store
from app.services.connections.client import ConnectionProblem

logger = logging.getLogger(__name__)

MAX_DESCRIPTION = 1000
MAX_FIELD_DESCRIPTION = 200
MAX_SCHEMA_CHARS = 6000
MAX_RESULT_CHARS = 200_000
MAX_ERROR_CHARS = 2000
_MAX_NAME = 64
_SCHEMA_DEPTH = 6
_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")


def _line(text: str, limit: int) -> str:
    text = " ".join(visible(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _simple(schema, definitions: dict, described: bool, depth=0) -> dict:
    """A schema without references, which not every model runtime follows."""
    if not isinstance(schema, dict) or depth > _SCHEMA_DEPTH:
        return {}
    reference = schema.get("$ref")
    if isinstance(reference, str):
        target = definitions.get(reference.rsplit("/", 1)[-1])
        schema = {**(target if isinstance(target, dict) else {}), **schema}
    result = {}

    def simple(value):
        return _simple(value, definitions, described, depth + 1)

    for name, value in schema.items():
        if name == "properties" and isinstance(value, dict):
            result[name] = {key: simple(field) for key, field in value.items()}
        elif name in ("items", "additionalProperties") and isinstance(value, dict):
            result[name] = simple(value)
        elif name in _LISTS and isinstance(value, list):
            result[name] = [simple(item) for item in value]
        elif name == "description" and isinstance(value, str):
            if described:
                result[name] = _line(value, MAX_FIELD_DESCRIPTION)
        elif name == "type" and (isinstance(value, str) or _is_names(value)):
            result[name] = value
        elif name == "required" and _is_names(value):
            result[name] = value
        elif name == "enum" and isinstance(value, list):
            result[name] = value
        elif name in ("minItems", "maxItems", "minimum", "maximum") and (
            isinstance(value, (int, float)) and not isinstance(value, bool)
        ):
            result[name] = value
        elif name in ("default", "format", "const"):
            result[name] = value
    return result


def _is_names(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def simple_schema(schema: dict) -> dict:
    definitions = schema.get("$defs") or schema.get("definitions") or {}
    definitions = definitions if isinstance(definitions, dict) else {}
    result = _simple(schema, definitions, True)
    if len(json.dumps(result)) > MAX_SCHEMA_CHARS:
        result = _simple(schema, definitions, False)
    return result


class ConnectedTool(BaseTool):
    tool_type = ToolType.CONNECTED
    connected = True

    def __init__(self, name: str, connection, tool: dict):
        self.name = name
        self.service = _line(connection.name, 80)
        self.display_name = _line(tool["title"], 120)
        self.description = _line(
            f"{self.service}: {self.display_name}. {tool['description']}", MAX_DESCRIPTION
        )
        self._schema = simple_schema(tool["parameters"])
        self._connection, self._tool = connection, tool
        # Sent without an answer: a second time could do the action twice.
        self._unanswered: set[str] = set()

    def get_parameters(self) -> dict:
        return self._schema.get("properties", {})

    def get_required_params(self) -> list[str]:
        return [name for name in self._schema.get("required", []) if name in self.get_parameters()]

    def approval(self, kwargs):
        return store.approval(self._connection, self._tool)

    async def execute(self, /, **kwargs) -> ToolResult:
        # Names with "_" belong to the application, unless the service has them too.
        arguments = {
            name: value
            for name, value in kwargs.items()
            if name in self.get_parameters() or not name.startswith("_")
        }
        sent = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
        if sent in self._unanswered:
            return self._failed(
                "This was already sent once and no answer came. It was not sent again, because "
                f"that could do it twice. Please look in {self.service}.",
                "Tell the user this.",
            )
        try:
            success, text = await store.call(
                self._connection.id, self._tool["fingerprint"], arguments
            )
        except store.ToolsChanged:
            return self._failed(
                f"{self.service} changed or removed this tool, or it was turned off. Nothing was "
                "sent. Please look at it in Brain → Connections.",
                "Tell the user this.",
            )
        except client.Unanswered:
            self._unanswered.add(sent)
            return self._failed(
                f"{self.service} gave no clear answer after this was sent, so it is not known "
                f"whether it was done. Please look in {self.service}.",
                "Do not call it again. Tell the user this.",
            )
        except ConnectionProblem as problem:
            return self._failed(f"{problem} Nothing was done in {self.service}.")
        if not success:
            return self._failed(text[:MAX_ERROR_CHARS] or "The service reported an error.")
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n[The rest of this very long answer was left out.]"
        return self._result(True, text or "Done. The service sent no text back.")

    def _failed(self, text: str, for_model: str = "") -> ToolResult:
        return self._result(False, text, for_model)

    def _result(self, success: bool, text: str, for_model: str = "") -> ToolResult:
        call = ToolCall(
            id="",
            type=self.tool_type,
            name=self.name,
            status="completed" if success else "error",
            title=self.display_name,
            completed_at=time.time(),
            output=text,
            error=None if success else text,
        )
        return ToolResult(success, f"{text} {for_model}".rstrip(), call)


class RequestTools(ToolRegistry):
    """The application's tools together with the connected ones of a request."""

    def __init__(self, registry, connected: dict[str, ConnectedTool]):
        super().__init__()
        self._registry, self._tools = registry, connected

    def get(self, name):
        return self._tools.get(name) or self._registry.get(name)

    def all_tools(self):
        return [*self._registry.all_tools(), *self._tools.values()]

    def has_tool(self, name):
        return self.get(name) is not None


def _name(service: str, tool: str, taken) -> str:
    def plain(text):
        return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")

    base = "_".join(part for part in (plain(service)[:20].strip("_"), plain(tool)) if part)
    base = base[:_MAX_NAME] or "connected_tool"
    name, number = base, 2
    while name in taken:
        suffix = f"_{number}"
        name = base[: _MAX_NAME - len(suffix)] + suffix
        number += 1
    return name


async def for_request(registry, *, allowed_only: bool) -> dict[str, ConnectedTool]:
    """*allowed_only* where nobody can answer a question."""
    try:
        rows = await store.usable(allowed_only=allowed_only)
    except Exception:
        logger.exception("The connected tools could not be read; going on without them")
        return {}
    tools: dict[str, ConnectedTool] = {}
    taken = {tool.name for tool in registry.all_tools()}
    for connection, definition in rows:
        name = _name(connection.name, definition["name"], taken)
        taken.add(name)
        tools[name] = ConnectedTool(name, connection, definition)
    return tools


async def choose(message: str, previous: str, available: dict) -> set[str]:
    """The connected tools to offer at once. The others are found on the way."""
    connected = {name: tool for name, tool in available.items() if tool.connected}
    if not connected or not message.strip() or message.startswith("/"):
        return set()
    limit = settings.AGENT_TOOL_ROUTING_MAX_TOOLS
    if settings.AGENT_TOOLS_BY_MEANING:
        try:
            found = await tool_meaning.choose_described(message, previous, available)
        except Exception:
            logger.exception("Choosing connected tools by meaning failed")
            found = None
        if found is not None:
            return set([name for name in found if name in connected][:limit])
    return _by_words(message, connected, limit)


async def of_service(name: str, message: str, available: dict) -> list[str]:
    """The tools of the service with this *name* that fit the message best."""
    wanted = routing.words(name.replace("_", " "))
    tools = {
        key: tool
        for key, tool in available.items()
        if tool.connected and routing.words(tool.service) == wanted
    }
    limit = settings.AGENT_TOOL_ROUTING_MAX_TOOLS
    if len(tools) <= limit:
        return list(tools)
    if settings.AGENT_TOOLS_BY_MEANING:
        try:
            if ranked := await tool_meaning.rank(message, tools):
                return ranked[:limit]
        except Exception:
            logger.exception("Ranking the tools of a service by meaning failed")
    asked = set(routing.words(message))
    return sorted(
        tools, key=lambda key: -len(asked & set(routing.words(tools[key].description)))
    )[:limit]


def named(message: str, available: dict) -> set[str]:
    """The connected tools that the words of a message ask for."""
    connected = {name: tool for name, tool in available.items() if tool.connected}
    return _by_words(message, connected, settings.AGENT_TOOL_ROUTING_MAX_TOOLS)


def _by_words(message: str, tools: dict[str, ConnectedTool], limit: int) -> set[str]:
    """Without meanings, a word of the service's name or the tool's title asks for it."""
    asked = {word for word in routing.words(message) if len(word) >= 4}
    named = {
        name: asked & set(routing.words(f"{tool.service} {tool.display_name}"))
        for name, tool in tools.items()
    }
    described = {name: asked & set(routing.words(tool.description)) for name, tool in tools.items()}
    shared = Counter(word for found in described.values() for word in found)
    fitting = [name for name in tools if named[name]]
    fitting.sort(key=lambda name: -sum(1 / shared[word] for word in described[name]))
    return set(fitting[:limit])

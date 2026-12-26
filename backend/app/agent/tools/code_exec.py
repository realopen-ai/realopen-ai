"""
Code execution tool — runs Python in a sandboxed subprocess.

The execution timeout is configurable (Brain ▸ Tools ▸ Code
Execution); the safety blocklist is deliberately NOT configurable.
"""

import ast
import asyncio
import contextlib
import logging
import os
import re
import signal
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from app.agent.base import BaseTool, ToolResult, ToolCall, ToolType
from app.agent.tools.config_base import (
    ConfigField,
    ToolConfigDefinition,
)
from app.config import settings
from app.services.sandbox.commands import persist_general_code_command

logger = logging.getLogger(__name__)

# Fallback execution timeout (seconds) when the persisted configuration
# predates the setting — the actual value lives in the tool config.
DEFAULT_TIMEOUT_S = 30

# Kept from each stream; a loop that prints without end must not fill memory.
MAX_OUTPUT_BYTES = 1_000_000

# What a script needs to start. The rest of the server's environment holds
# passwords and API keys, which generated code has no reason to read.
_ENVIRONMENT = {"PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "VIRTUAL_ENV"}


# In the home folder: keys, sign-ins, shell history and browser data.
_PRIVATE_HOME = (
    ".ssh .aws .azure .gnupg .kube .docker .netrc .git-credentials .npmrc .pypirc .claude .codex "
    ".config/gh .config/gcloud .config/google-chrome .config/chromium .mozilla .local/share/keyrings "
    ".zsh_history .bash_history .python_history .ollama/id_ed25519 "
    "Library/Keychains Library/Cookies Library/Mail Library/Messages Library/Safari"
).split() + ["Library/Application Support"]


def _private_paths() -> list[str]:
    """The app's own files, with chats, keys and settings, and those of the user."""
    backend = Path(__file__).resolve().parents[3]
    paths = [backend, settings.get_data_dir(), *(Path.home() / name for name in _PRIVATE_HOME)]
    if (backend.parent / "profiles.yml").is_file():  # not "/" in the Docker image
        paths.append(backend.parent)
    if os.environ.get("REALOPEN_HOME"):  # settings and backups of the installed app
        paths.append(Path(os.environ["REALOPEN_HOME"]))
    return [str(path) for path in paths]


def _show_last_value(code: str) -> str:
    """Print the last value of a script that prints nothing, as a notebook does."""
    body = ast.parse(code).body
    if not body or re.search(r"\bprint\b|\bstdout\b", code):
        return code
    last = body[-1]
    if isinstance(last, ast.Expr):
        lines = code.encode().splitlines(keepends=True)
        start = sum(map(len, lines[: last.lineno - 1])) + last.col_offset
        end = sum(map(len, lines[: last.end_lineno - 1])) + last.end_col_offset
        source = code.encode()
        # The same line, so that errors still name the right one.
        shown = b"(lambda _: _ is None or print(_))((" + source[start:end] + b"))"
        return (source[:start] + shown + source[end:]).decode()
    if isinstance(last, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        target = last.targets[0] if isinstance(last, ast.Assign) else last.target
        if isinstance(target, ast.Name) and last.value is not None:
            return f"{code}\nprint({target.id})"
    return code


async def _collect(stream: asyncio.StreamReader, kept: bytearray) -> None:
    while chunk := await stream.read(65536):
        kept.extend(chunk[: MAX_OUTPUT_BYTES - len(kept)])


def _text(kept: bytearray) -> str:
    text = kept.decode("utf-8", errors="replace")
    return text + "\n[output cut]" if len(kept) >= MAX_OUTPUT_BYTES else text


async def _run_script(path: str, timeout_s: int) -> tuple[str, str, int]:
    process = await asyncio.create_subprocess_exec(
        "python3",
        str(Path(__file__).with_name("code_guard.py")),
        path,
        *_private_paths(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd="/tmp",
        env={
            **{name: value for name, value in os.environ.items() if name in _ENVIRONMENT},
            "PYTHONIOENCODING": "utf-8",
            # Lines printed before a timeout are still shown.
            "PYTHONUNBUFFERED": "1",
        },
        start_new_session=True,
    )
    stdout, stderr = bytearray(), bytearray()
    try:
        async with asyncio.timeout(timeout_s):
            await asyncio.gather(
                _collect(process.stdout, stdout), _collect(process.stderr, stderr), process.wait()
            )
    except TimeoutError:
        message = f"Error: Code execution timed out ({timeout_s}s)"
        return _text(stdout), "\n".join(filter(None, [_text(stderr).strip(), message])), 1
    finally:
        # Also after Stop: neither the script nor anything it started stays.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
    return _text(stdout), _text(stderr), process.returncode


class CodeExecTool(BaseTool):
    name = "use_code_exec"
    display_name = "Code Execution"
    description = (
        "Execute Python code and return the output. "
        "Use only for isolated calculations, data processing, or scripting. "
        "It cannot access the coding workspace or build/run applications; "
        "delegate those tasks to the workspace coder. "
        "Only printed output is captured — always print results."
    )
    tool_type = ToolType.CODE_EXEC
    runs_unloaded = True

    param_aliases = {"code": "code", "script": "code", "program": "code"}

    def get_parameters(self) -> dict:
        return {
            "code": {
                "type": "string",
                "description": "Python code to execute. Print final results.",
            },
        }

    def get_required_params(self) -> List[str]:
        return ["code"]

    async def execute(
        self,
        *,
        code: str,
        language: str = "python",
        conversation_id: str | None = None,
        **kwargs,
    ) -> ToolResult:
        """Execute code and return the output."""
        if os.name == "nt":  # the guard around the code is not made for it
            return ToolResult(success=False, output="Code cannot be run on Windows yet.")
        if not code or not code.strip():
            return self.invalid_arguments("Provide non-empty Python code.")
        if language not in ("python", "python3"):
            return self.invalid_arguments(
                f"Unsupported language: {language}. Use python or python3."
            )
        try:
            ast.parse(code)
        except SyntaxError as exc:
            return self.invalid_arguments(
                f"Invalid Python syntax at line {exc.lineno}, column {exc.offset}: {exc.msg}"
            )
        start = time.time()
        tool_call = ToolCall(
            id=f"tc-code-{int(start * 1000)}",
            type=self.tool_type,
            name=self.name,
            status="running",
            title="Running code",
            language=language,
            code=code,
            started_at=start,
        )

        try:
            stdout, stderr, exit_code = await self._run_code(_show_last_value(code), language)
            output = stdout
            if stderr:
                output += f"\n[stderr]:\n{stderr}"
            output = output.strip()
            tool_call.status = "completed"
            tool_call.completed_at = time.time()
            tool_call.output = output
            tool_call.exit_code = exit_code

            try:
                await persist_general_code_command(
                    conversation_id,
                    command=code,
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=exit_code,
                    started_at=datetime.utcfromtimestamp(start),
                    completed_at=datetime.utcnow(),
                )
            except Exception as exc:
                logger.warning("Could not persist code execution history: %s", exc)

            shown = output or "(nothing was printed: print the result to see it)"
            result_text = f"Code execution output (exit code {exit_code}):\n{shown}"
            return ToolResult(
                success=exit_code == 0, output=result_text, tool_call=tool_call
            )

        except Exception as e:
            logger.error("Code execution failed: %s", e)
            tool_call.status = "error"
            tool_call.completed_at = time.time()
            tool_call.error = str(e)
            return ToolResult(
                success=False,
                output=f"Code execution failed: {e}",
                tool_call=tool_call,
            )

    async def _run_code(self, code: str, language: str) -> tuple[str, str, int]:
        """Run code in a subprocess with the configured timeout."""
        if language not in ("python", "python3"):
            return "", f"Unsupported language: {language}", 1

        workspace_markers = (
            "/workspace",
            "from fastapi",
            "import fastapi",
            "uvicorn",
            "django",
        )
        code_lower = code.lower()
        if any(marker in code_lower for marker in workspace_markers) or re.search(
            r"\b(?:import|from)\s+flask\b", code_lower
        ):
            return (
                "",
                "Code execution is isolated and cannot build or modify workspace "
                "applications. Use delegate_to_coder for that work.",
                1,
            )

        # Basic safety: block dangerous imports
        blocked = {"os.system", "subprocess", "shutil.rmtree", "__import__('os')"}
        for b in blocked:
            if b in code_lower:
                return "", f"Blocked dangerous operation: {b}", 1

        timeout_s = _configured_timeout_s()

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, encoding="utf-8"
        ) as f:
            f.write(code)
            tmp_path = f.name

        try:
            return await _run_script(tmp_path, timeout_s)
        finally:
            Path(tmp_path).unlink(missing_ok=True)


# ── Configuration definition (Brain ▸ Tools ▸ Code Execution) ─────


def _configured_timeout_s() -> int:
    """The persisted execution timeout (custom.timeout_s).

    Read at every execution — UI changes apply immediately.
    """
    from app.agent.tools import config_store

    cfg = config_store.get_tool_config("use_code_exec") or {}
    try:
        value = int((cfg.get("custom") or {}).get("timeout_s", DEFAULT_TIMEOUT_S))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_S
    return max(1, min(600, value))


def _validate_code_exec_custom(custom: Dict[str, Any]) -> Dict[str, Any]:
    """Validate the custom settings; returns the cleaned object."""
    if not isinstance(custom, dict):
        raise ValueError("'custom' must be an object")
    if "timeout_s" in custom:
        try:
            v = float(custom["timeout_s"])
        except (TypeError, ValueError):
            raise ValueError("'timeout_s' must be a number")
        if v <= 0 or v > 600:
            raise ValueError("'timeout_s' must be between 1 and 600")
        custom["timeout_s"] = int(v)
    return custom


CODE_EXEC_CONFIG = ToolConfigDefinition(
    tool_name="use_code_exec",
    display_name="Code Execution",
    description=(
        "Execute Python code and return the output. "
        "Use only for isolated calculations, data processing, or scripting; "
        "workspace application work belongs to the workspace coder. "
        "Only printed output is captured — always print results."
    ),
    custom_defaults={"timeout_s": DEFAULT_TIMEOUT_S},
    custom_schema=[
        {
            "key": "execution",
            "label": "Execution",
            "fields": [
                ConfigField(
                    "timeout_s",
                    "Timeout (s)",
                    "int",
                    default=DEFAULT_TIMEOUT_S,
                    help="Maximum seconds a script may run before it is killed",
                ).to_dict(),
            ],
        },
    ],
    validate_custom=_validate_code_exec_custom,
)

TOOL_CONFIG = CODE_EXEC_CONFIG


# Register the tool

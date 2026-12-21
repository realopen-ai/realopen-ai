"""Exercise architecture rules with valid code and representative regressions."""

from pathlib import Path
import runpy
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
check_architecture = runpy.run_path(str(ROOT / "scripts/check-architecture.py"))[
    "check_architecture"
]


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def project(tmp_path):
    for package in [
        "app",
        "app/services",
        "app/api",
        "app/core",
        "app/agent",
        "app/agent/tools",
        "app/agent/coder",
        "app/agent/coder/tools",
    ]:
        write(tmp_path, f"backend/{package}/__init__.py", '"""Package."""\n')
    write(tmp_path, "backend/app/api/reports.py", "")
    write(tmp_path, "backend/app/core/helper.py", "VALUE = 1\n")
    return tmp_path


def test_repository_architecture():
    assert check_architecture(ROOT) == []


@pytest.mark.parametrize(
    "source",
    [
        "import app.api.reports\n",
        'import_module("app.api.reports")\n',
        "from app.api import reports\n",
        "from app import api\n",
        "from ...api import reports\n",
        "def load():\n    from app.api import reports\n",
    ],
)
@pytest.mark.parametrize("layer", ["services", "agent"])
def test_forbidden_endpoint_imports_include_lazy_and_relative_forms(project, source, layer):
    write(project, f"backend/app/{layer}/nested/worker.py", source)
    assert any("must not import HTTP endpoints" in error for error in check_architecture(project))


@pytest.mark.parametrize(
    "source",
    [
        "import app.services.legacy\n",
        "from app.services.legacy import read\n",
        "from app.services import legacy\n",
        "from .legacy import read\n",
        'patch("app.services.legacy.read")\n',
        'import_module("app.services.legacy")\n',
    ],
)
def test_missing_modules_and_string_targets_are_rejected(project, source):
    write(project, "backend/app/services/consumer.py", source)
    assert any("unresolved local Python target" in error for error in check_architecture(project))


@pytest.mark.parametrize(
    "body", ["from . import web_search\n", "register_tools()\n", "TOOLS = []\n"]
)
@pytest.mark.parametrize("package", ["agent/tools", "agent/coder", "agent/coder/tools"])
def test_tool_initializers_cannot_load_implementations_or_register_tools(project, body, package):
    write(project, f"backend/app/{package}/__init__.py", body)
    assert any(
        "keep tool package initializers lightweight" in error
        for error in check_architecture(project)
    )


def test_exports_module_attributes_and_non_import_strings_are_allowed(project):
    write(project, "backend/app/services/__init__.py", "from app.core.helper import VALUE\n")
    write(
        project,
        "backend/app/services/client.py",
        """from app.services import VALUE
from app.core import helper
import app.core.helper as helper_alias
patch("app.core.helper.VALUE")
filename = "app.py"
logger = "app.debug.timer"
""",
    )
    assert check_architecture(project) == []


def test_docstrings_and_future_annotations_are_allowed_in_tool_initializers(project):
    write(
        project,
        "backend/app/agent/tools/__init__.py",
        '"""Tools."""\nfrom __future__ import annotations\n',
    )
    assert check_architecture(project) == []


def test_syntax_errors_report_the_file(project):
    write(project, "backend/app/services/broken.py", "def broken(:\n")
    assert any("broken.py" in error for error in check_architecture(project))


@pytest.mark.parametrize("invalid", [False, True])
def test_cli_runs_without_site_packages_and_returns_ci_exit_code(project, invalid):
    script = project / "scripts/check-architecture.py"
    write(
        project,
        "scripts/check-architecture.py",
        (ROOT / "scripts/check-architecture.py").read_text(),
    )
    if invalid:
        write(project, "backend/app/services/broken.py", "from app.services import legacy\n")
    result = subprocess.run(
        [sys.executable, "-S", str(script)], capture_output=True, text=True, timeout=10
    )
    assert result.returncode == (1 if invalid else 0), result.stdout + result.stderr
    if invalid:
        assert "services/broken.py:1" in result.stderr
    else:
        assert "Architecture checks passed" in result.stdout

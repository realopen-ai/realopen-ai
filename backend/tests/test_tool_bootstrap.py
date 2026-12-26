"""Explicit tool startup must be complete, repeatable, and free of import side effects."""

import json
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


def run_isolated(code):
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(
    "module",
    [
        "app.agent.tools",
        "app.agent.tools.config_store",
        "app.agent.tools.web_search",
        "app.agent.coder.tools",
        "app.agent.coder.tools.commands",
    ],
)
def test_importing_tools_and_helpers_does_not_register_tools(module):
    assert run_isolated(f"""
        import importlib, json, sys
        from app.agent.base import get_tool_registry
        from app.agent.tools.config_base import config_registry
        importlib.import_module({module!r})
        assert "app.agent.bootstrap" not in sys.modules
        assert "app.agent.coder.registry" not in sys.modules
        print(json.dumps({{
            "tools": len(get_tool_registry().all_tools()),
            "configs": len(config_registry.all_definitions()),
        }}))
    """) == {"tools": 0, "configs": 0}


def test_bootstrap_keeps_tool_order_and_is_safe_to_repeat_concurrently():
    actual = run_isolated("""
        from concurrent.futures import ThreadPoolExecutor
        import json
        from app.agent.bootstrap import register_tools
        from app.agent.base import get_tool_registry
        from app.agent.tools.config_base import config_registry
        registry = get_tool_registry()
        calls = []
        original = registry.register
        def record(tool):
            calls.append(tool.name)
            original(tool)
        registry.register = record
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _: register_tools(), range(4)))
        tools = registry.all_tools()
        assert calls == [tool.name for tool in tools]
        disabled = tools[0]
        registry.unregister(disabled.name)
        register_tools()
        assert not registry.has_tool(disabled.name)
        assert registry._backup[disabled.name] is disabled
        assert all(registry._backup[tool.name] is tool for tool in tools)
        from app.agent.coder.registry import CODER_TOOLS
        print(json.dumps({
            "names": [tool.name for tool in tools],
            "configs": [item.tool_name for item in config_registry.all_definitions()],
            "coder_names": [schema["function"]["name"] for schema in CODER_TOOLS],
        }))
    """)
    assert actual == {
        "names": [
            "use_websearch",
            "use_vision",
            "search_images",
            "use_code_exec",
            "use_webfetch",
            "use_image_gen",
            "use_video_gen",
            "rag_search",
            "query_tables",
            "extract_fields",
            "manage_memory",
            "search_past_conversations",
            "use_report_gen",
            "use_pptx_gen",
            "use_excel_gen",
            "delegate_to_coder",
            "load_skill",
            "create_flashcard_deck",
            "create_study_note",
            "create_quiz",
            "discover_tools",
            "read_tool_result",
            "list_artifacts",
            "read_artifact",
            "update_artifact",
            "export_artifact",
            "summarize_artifact",
        ],
        "configs": [
            "use_websearch",
            "use_vision",
            "search_images",
            "use_code_exec",
            "use_webfetch",
            "use_image_gen",
            "use_video_gen",
            "rag_search",
            "search_past_conversations",
            "use_report_gen",
            "use_pptx_gen",
            "use_excel_gen",
        ],
        "coder_names": [
            "scaffold_crud_app",
            "scaffold_project",
            "check_preview",
            "load_skill",
            "setup_python_project",
            "list_files",
            "read_file",
            "edit_file",
            "write_file",
            "search_files",
            "run_command",
            "run_tests",
            "install_dependencies",
            "run_checks",
            "run_browser_tests",
            "start_preview",
            "update_plan",
        ],
    }


def test_bootstrap_can_retry_without_partial_registration_after_import_failure():
    assert run_isolated("""
        import json
        from app.agent import bootstrap
        from app.agent.base import get_tool_registry
        from app.agent.tools.config_base import config_registry
        original = bootstrap.import_module
        def fail(name):
            if name.endswith(".vision"):
                raise RuntimeError("import failed")
            return original(name)
        bootstrap.import_module = fail
        try:
            bootstrap.register_tools()
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected import failure")
        assert not get_tool_registry().all_tools()
        assert not config_registry.all_definitions()
        bootstrap.import_module = original
        bootstrap.register_tools()
        print(json.dumps({"tools": len(get_tool_registry().all_tools())}))
    """) == {"tools": 27}

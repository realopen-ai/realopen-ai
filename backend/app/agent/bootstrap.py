"""Explicit, idempotent startup registration for built-in agent tools.

Importing a tool or configuration helper does not populate the registries.
Application startup calls register_tools before applying module toggles or
loading persisted configuration. Repeated calls preserve those runtime choices.
Add built-ins to _TOOL_MODULES in their intended schema order; each module may
declare TOOL_CONFIG alongside its implementation.
"""

from importlib import import_module
from threading import RLock

from app.agent.base import get_tool_registry
from app.agent.tools.config_base import register_config

_TOOL_MODULES = (
    ("app.agent.tools.web_search", ("WebSearchTool",)),
    ("app.agent.tools.vision", ("VisionTool",)),
    ("app.agent.tools.search_images", ("SearchImagesTool",)),
    ("app.agent.tools.code_exec", ("CodeExecTool",)),
    ("app.agent.tools.web_fetch", ("WebFetchTool",)),
    ("app.agent.tools.image_gen", ("ImageGenTool",)),
    ("app.agent.tools.video_gen", ("VideoGenTool",)),
    ("app.agent.tools.rag_search", ("RagSearchTool",)),
    ("app.agent.tools.query_tables", ("QueryTablesTool",)),
    ("app.agent.tools.extract_fields", ("ExtractFieldsTool",)),
    ("app.agent.tools.manage_memory", ("ManageMemoryTool",)),
    ("app.agent.tools.search_past_conversations", ("SearchPastConversationsTool",)),
    ("app.agent.tools.report_gen", ("ReportGenTool",)),
    ("app.agent.tools.pptx_gen", ("PptxGenTool",)),
    ("app.agent.tools.excel_gen", ("ExcelGenTool",)),
    ("app.agent.coder.agent", ("CoderAgent",)),
    ("app.agent.tools.load_skill", ("LoadSkillTool",)),
    ("app.agent.tools.flashcards", ("CreateFlashcardDeckTool",)),
    ("app.agent.tools.notes", ("CreateStudyNoteTool",)),
    ("app.agent.tools.quizzes", ("CreateQuizTool",)),
    ("app.agent.tools.discovery", ("DiscoverToolsTool", "ReadToolResultTool")),
    (
        "app.agent.tools.artifacts",
        (
            "ListArtifactsTool",
            "ReadArtifactTool",
            "UpdateArtifactTool",
            "ExportArtifactTool",
            "SummarizeArtifactTool",
        ),
    ),
)

_lock = RLock()
_initialized = False


def register_tools() -> None:
    """Register built-ins once, retaining existing instances and disabled tools."""
    global _initialized
    with _lock:
        if _initialized:
            return
        tools = []
        definitions = []
        for module_name, class_names in _TOOL_MODULES:
            module = import_module(module_name)
            tools.extend(getattr(module, name)() for name in class_names)
            definition = getattr(module, "TOOL_CONFIG", None)
            if definition is not None:
                definitions.append(definition)
        registry = get_tool_registry()
        for definition in definitions:
            register_config(definition)
        for tool in tools:
            registry.register(tool)
        _initialized = True

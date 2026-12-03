"""Tool exports

All tools are imported here so they register themselves in the global
ToolRegistry on startup. The module system then conditionally activates
or deactivates tools based on which modules are enabled.
"""

from app.agent.tools.web_search import WebSearchTool
from app.agent.tools.vision import VisionTool
from app.agent.tools.search_images import SearchImagesTool
from app.agent.tools.code_exec import CodeExecTool
from app.agent.tools.web_fetch import WebFetchTool
from app.agent.tools.image_gen import ImageGenTool
from app.agent.tools.video_gen import VideoGenTool
from app.agent.tools.rag_search import RagSearchTool
from app.agent.tools.manage_memory import ManageMemoryTool
from app.agent.tools.search_past_conversations import SearchPastConversationsTool
from app.agent.tools.report_gen import ReportGenTool
from app.agent.tools.pptx_gen import PptxGenTool
from app.agent.tools.excel_gen import ExcelGenTool
from app.agent.tools.delegate_coder import CoderAgent
from app.agent.tools.load_skill import LoadSkillTool
from app.agent.tools.flashcards import CreateFlashcardDeckTool
from app.agent.tools.notes import CreateStudyNoteTool
from app.agent.tools.quizzes import CreateQuizTool
from app.agent.tools.discovery import DiscoverToolsTool, ReadToolResultTool

__all__ = [
    "DiscoverToolsTool",
    "ReadToolResultTool",
    "WebSearchTool",
    "VisionTool",
    "SearchImagesTool",
    "CodeExecTool",
    "WebFetchTool",
    "ImageGenTool",
    "VideoGenTool",
    "RagSearchTool",
    "ManageMemoryTool",
    "SearchPastConversationsTool",
    "ReportGenTool",
    "PptxGenTool",
    "ExcelGenTool",
    "CoderAgent",
    "LoadSkillTool",
    "CreateFlashcardDeckTool",
    "CreateStudyNoteTool",
    "CreateQuizTool",
    "ListArtifactsTool",
    "ReadArtifactTool",
    "UpdateArtifactTool",
    "ExportArtifactTool",
    "SummarizeArtifactTool",
]
from .artifacts import (
    ListArtifactsTool,
    ReadArtifactTool,
    UpdateArtifactTool,
    ExportArtifactTool,
    SummarizeArtifactTool,
)

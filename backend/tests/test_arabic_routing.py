"""Arabic requests expose the tool they ask for."""

import pytest

from app.agent import routing
from app.agent.base import ToolRegistry
from app.agent.tools.code_exec import CodeExecTool
from app.agent.tools.pptx_gen import PptxGenTool
from app.agent.tools.web_search import WebSearchTool


@pytest.fixture
def registry():
    registry = ToolRegistry()
    for tool in (CodeExecTool(), PptxGenTool(), WebSearchTool()):
        registry.register(tool)
    return registry


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("ابحث في الويب عن آخر أخبار الذكاء الاصطناعي", {"use_websearch"}),
        ("شغّل كود بايثون لحساب أعداد فيبوناتشي", {"use_code_exec"}),
        ("احسب أعداد فيبوناتشي", {"use_code_exec"}),
        ("اِحْسِبْ أعداد فيبوناتشي", {"use_code_exec"}),
        ("أنشئ عرضًا تقديميًا عن المغرب", {"use_pptx_gen"}),
        ("اقترح برنامج تدريب رياضي لأسبوع", set()),
        ("اشرح كيف تعمل نماذج اللغة", set()),
    ],
)
def test_arabic_requests_select_their_tool(registry, query, expected):
    assert routing.select_tools(query, registry, {}) == expected

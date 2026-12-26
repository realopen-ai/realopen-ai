"""A file that the reply calls ready, but that no tool made."""

import pytest

from app.agent import service
from app.agent.claimed_files import claimed_file_tool
from tests.test_agent_protocol import agent as agent_fixture
from tests.test_agent_protocol import call, run, script

ASKED = "Get the total of every invoice, and put them in an Excel file."
CLAIM = "I read them all.I can see the Excel file has already been created successfully."
EXCEL = {"use_excel_gen"}


@pytest.fixture
def agent(monkeypatch):
    return agent_fixture.__wrapped__(monkeypatch)


@pytest.mark.parametrize(
    "request_text, reply",
    [
        (ASKED, CLAIM),
        ("Mets les totaux dans un fichier Excel", "Le fichier Excel est prêt au téléchargement."),
        ("ضع المجموع في ملف إكسل", "تم إنشاء ملف إكسل بنجاح."),
    ],
)
def test_a_claimed_file_is_noticed(request_text, reply):
    assert claimed_file_tool(request_text, reply, EXCEL, set()) == "use_excel_gen"
    assert claimed_file_tool(request_text, reply, EXCEL, EXCEL) is None
    assert claimed_file_tool(request_text, reply, set(), set()) is None


@pytest.mark.parametrize(
    "request_text, reply",
    [
        ("Where is the Excel file you made?", "The Excel file was created earlier."),
        ("How do I create an Excel file?", "The Excel file is ready once you save it."),
        (ASKED, "The Excel file could not be created."),
        (ASKED, "Which columns do you want in the Excel file?"),
        (ASKED, "Once you upload the invoices, the Excel file will be created."),
        ("Summarize the spreadsheet", "The spreadsheet was created in May."),
        ("Mets tout dans un fichier Excel", "Je n'ai pas créé le fichier Excel."),
    ],
)
def test_other_replies_are_left_alone(request_text, reply):
    assert claimed_file_tool(request_text, reply, EXCEL, set()) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("made", [True, False])
async def test_the_model_is_told_once_to_make_the_file(agent, monkeypatch, made):
    registry = service.get_tool_registry()
    agent.name = "use_excel_gen"
    registry.register(agent)
    monkeypatch.setattr(service, "_select_tools", lambda _: set())
    second = [{"content": CLAIM, "done": True}]
    if made:
        second = [{"tool_calls": [call({"input": "totals"}, "use_excel_gen")], "done": True}]
    captured = script(
        monkeypatch,
        [[{"content": CLAIM, "done": True}], second, [{"content": "Here it is.", "done": True}]],
    )
    events = await run([{"role": "user", "content": ASKED}])
    assert "does not exist" in str(captured[1]["messages"])
    assert CLAIM not in str(captured[1]["messages"])
    assert len(captured) == (3 if made else 2)
    assert ("No file was made" in str(events)) is not made
    assert [item["input"] for item in agent.executed] == (["totals"] if made else [])
    assert events[-1]["event"] == "done"

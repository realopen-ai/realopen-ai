"""Named values are copied out of documents, checked against their page, never guessed."""

import asyncio
import json
import uuid

import pytest

from app.agent.base import ToolRegistry
from app.agent.routing import select_tools
from app.agent.tools import extract_fields
from app.agent.tools.extract_fields import ExtractFieldsTool
from app.services.documents.document_tables import Source
from app.services.documents.fields import MAX_PARTS, PART, read_fields
from app.services.inference import providers

INVOICE = [
    (1, "ACME Lamps\n12 Long Street\nInvoice **No. 2025-014**\nDate: 3 March 2025"),
    (2, "Lamp 40,00\nChair 1 210,50\nTotal due: 1 250,50 €\nReference 15010"),
]


def _read(pages, names, *answers):
    given = iter(answers)
    questions = []

    async def ask(question, schema):
        questions.append(question)
        answer = next(given, {})
        return answer if isinstance(answer, str) else json.dumps(answer)

    return asyncio.run(read_fields(pages, names, ask)), questions


def _one(value, pages=INVOICE):
    found, _ = _read(pages, ["x"], {"x": [value]})
    return [(item.text, item.page) for item in found.values["x"]]


def test_values_come_with_their_page_and_line():
    found, questions = _read(
        INVOICE, ["Date", "Total"], {"Date": ["3 March 2025"], "Total": ["1 250,50 €"]}
    )
    assert len(questions) == 1 and "[Page 2]" in questions[0]
    assert (found.values["Date"][0].page, found.values["Total"][0].page) == (1, 2)
    assert found.values["Total"][0].near == "Total due: 1 250,50 €"
    assert found.notes == []


@pytest.mark.parametrize(
    "value",
    ["1250,50 €", "1 250,50€", "acme lamps", "No. 2025-014", "ACME Lamps, 12 Long Street"[:10]],
)
def test_small_differences_of_writing_are_accepted(value):
    assert _one(value)


@pytest.mark.parametrize(
    "value",
    ["4 March 2025", "1 250,60 €", "150", "250", "1501", "50", "Lam", "Acme Lamps Ltd", "€"],
)
def test_what_is_not_on_the_page_is_left_out(value):
    found, _ = _read(INVOICE, ["x"], {"x": [value]})
    assert found.values["x"] == []
    assert "left out" in found.notes[0]


def test_a_value_over_two_lines():
    assert _one("ACME Lamps 12 Long Street") == [("ACME Lamps 12 Long Street", 1)]


def test_missing_values_stay_empty():
    found, _ = _read(INVOICE, ["a", "b", "c"], {"a": [], "b": ["N/A"], "c": None})
    assert found.values == {"a": [], "b": [], "c": []}
    assert found.notes == []


def test_different_values_are_all_kept_and_the_same_one_once():
    pages = [(1, "Total 10\n" + "x " * PART), (9, "Total 12"), (10, "Total 10")]
    found, questions = _read(pages, ["Total"], {"Total": ["10"]}, {}, {}, {"Total": ["12", "10"]})
    assert len(questions) >= 3
    assert "10" in [value.text for value in found.values["Total"]]
    assert len({value.text for value in found.values["Total"]}) == len(found.values["Total"])


def test_an_unusable_answer_is_said():
    found, _ = _read(INVOICE, ["x"], "Sorry, I cannot do that.")
    assert found.values == {"x": []}
    assert "no usable answer for page 1 to 2" in found.notes[0]


def test_a_long_document_is_read_where_the_fields_are_mentioned():
    pages = [(number, f"{'word ' * 1100}") for number in range(1, 61)]
    pages[40] = (41, "The tenant pays the deposit of 900 EUR.")
    found, questions = _read(pages, ["Deposit"], *[{}] * MAX_PARTS)
    assert len(questions) == MAX_PARTS
    assert any("[Page 41]" in question for question in questions)
    assert "[Page 1]" in questions[0] and "[Page 60]" in questions[-1]
    assert "of 60 pages were read" in found.notes[0]


@pytest.fixture
def tool(monkeypatch):
    def prepare(sources, answers):
        async def readable(*_, tables):
            assert tables is False
            return sources

        async def chat_once(model, messages, **_):
            assert model == "chat-model"
            text = messages[1]["content"]
            answer = next(value for key, value in answers.items() if key in text)
            return {"message": {"content": json.dumps(answer)}}

        monkeypatch.setattr(extract_fields, "readable_sources", readable)
        monkeypatch.setattr(providers, "chat_once", chat_once)
        return ExtractFieldsTool()

    return prepare


def _source(name, text):
    return Source(uuid.uuid4(), name, data=text.encode())


@pytest.mark.asyncio
async def test_one_row_for_each_document(tool):
    sources = [_source("a.txt", "Total: 40 EUR"), _source("b.txt", "Nothing here")]
    queue = asyncio.Queue()
    result = await tool(sources, {"40": {"Total": ["40 EUR"]}, "Noth": {"Total": ["55"]}}).execute(
        fields=["Total"], _chat_model="chat-model", _event_queue=queue
    )
    assert result.success
    assert "| a.txt | 40 EUR |" in result.output
    assert "| b.txt |  |" in result.output
    assert "b.txt: 1 value(s) of the model were left out" in result.output
    assert queue.get_nowait()["title"] == "Reading a.txt (1/2)"


@pytest.mark.asyncio
async def test_documents_are_chosen_by_name(tool):
    sources = [_source("a.txt", "Total: 40"), _source("b.txt", "Total: 50")]
    extract = tool(sources, {"40": {"Total": ["40"]}, "50": {"Total": ["50"]}})
    result = await extract.execute(fields="Total", documents=["b.txt"], _chat_model="chat-model")
    assert "| b.txt | 50 |" in result.output and "| a.txt" not in result.output
    assert "Not read, because documents did not name them: a.txt." in result.output
    both = [f"{sources[0].id}:a.txt", str(sources[1].id)]
    result = await extract.execute(fields="Total", documents=both, _chat_model="chat-model")
    assert "| a.txt | 40" in result.output and "| b.txt | 50" in result.output
    assert "Not read" not in result.output
    unknown = await extract.execute(fields=["Total"], documents=["c"], _chat_model="chat-model")
    assert not unknown.success and "- a.txt" in unknown.output and "(ID" not in unknown.output
    partly = await extract.execute(
        fields=["Total"], documents=["a.txt", "c"], _chat_model="chat-model"
    )
    assert "| a.txt | 40" in partly.output and "No single document fits: c." in partly.output
    wrong_id = [str(uuid.uuid4())]
    result = await extract.execute(fields="Total", documents=wrong_id, _chat_model="chat-model")
    assert "| a.txt | 40" in result.output and "| b.txt | 50" in result.output
    many = await tool([_source(f"{n}.txt", "x") for n in range(11)], {}).execute(fields=["Total"])
    assert not many.success and "At most 10" in many.output


@pytest.mark.asyncio
async def test_without_fields_or_documents(tool):
    assert not (await tool([], {}).execute(fields=[])).success
    assert "no documents" in (await tool([], {}).execute(fields=["Total"])).output


@pytest.mark.parametrize(
    "question",
    [
        "Put the number and total of every invoice in an Excel file.",
        "Mets le numéro et le total de chaque facture dans un fichier Excel.",
        "ضع رقم ومجموع كل فاتورة في ملف إكسل",
    ],
)
def test_the_tool_is_offered_for_one_kind_of_document(question):
    registry = ToolRegistry()
    registry.register(ExtractFieldsTool())
    assert "extract_fields" in select_tools(question, registry, {})
    assert "extract_fields" not in select_tools("Tell me a joke.", registry, {})


@pytest.mark.asyncio
async def test_ids_are_shown_for_files_with_the_same_name(tool):
    sources = [_source("a.txt", "Total: 40"), _source("a.txt", "Total: 50")]
    result = await tool(sources, {}).execute(fields="Total", documents=["a"])
    assert not result.success and str(sources[1].id) in result.output


@pytest.mark.parametrize(
    "names, added",
    [
        (["Due date", "Total"], True),
        (["Échéance"], True),
        (["Date de livraison"], True),
        (["تاريخ الاستحقاق"], True),
        (["Due date", "Invoice date"], False),
        (["Échéance", "Date de la facture"], False),
        (["Date", "Due date"], False),
        (["Date"], False),
        (["Invoice date"], False),
        (["Total"], False),
    ],
)
def test_the_date_of_the_document_is_kept_apart_from_others(names, added):
    answer = {"Date of the document": ["3 March 2025"], names[0]: []}
    found, questions = _read(INVOICE, names, answer)
    assert ("Date of the document" in questions[0]) is added
    assert list(found.values) == names and found.notes == []


@pytest.mark.parametrize("name", ["Due date", "due_date", "Date d'échéance", "تاريخ الاستحقاق"])
@pytest.mark.parametrize("given", ["432,00 DH", "432,00"])
def test_an_amount_is_not_a_date(name, given):
    page = "Facture 2025-118 du 6 mai 2025\nNet à payer 432,00 DH"
    found, _ = _read([(1, page)], [name], {name: [given]})
    assert found.values[name] == []
    assert "not a date" in " ".join(found.notes)


@pytest.mark.parametrize("given", ["6 mai 2025", "06/05/2025", "2025", "30 jours"])
def test_dates_and_delays_stay(given):
    found, _ = _read([(1, f"Échéance : {given}")], ["Due date"], {"Due date": [given]})
    assert [value.text for value in found.values["Due date"]] == [given]

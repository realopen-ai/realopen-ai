"""The chat tool that asks the tables of a document, and which documents it may read."""

import io
import uuid
from types import SimpleNamespace

import pytest
from fastapi import UploadFile

from app.agent.tools import query_tables
from app.agent.tools.query_tables import QueryTablesTool
from app.services.chat import temporary
from app.services.documents import document_tables
from app.services.documents.document_tables import Source

CSV = "Product,Price €,Kind\n" + "\n".join(
    f"Lamp {n},{n},{'big' if n % 2 else 'small'}" for n in range(1, 151)
)


def _source(name="prices.csv", text=CSV):
    return Source(uuid.uuid4(), name, data=text.encode())


@pytest.fixture
def ask(monkeypatch):
    async def run(sources, **arguments):
        async def readable(*_):
            return sources

        monkeypatch.setattr(query_tables, "readable_sources", readable)
        return await QueryTablesTool().execute(**arguments)

    return run


@pytest.mark.asyncio
async def test_without_a_query_the_tables_are_described(ask):
    result = await ask([_source()])
    assert result.success
    assert "Table t1 " in result.output and "150 rows" in result.output
    assert "kind (text)" in result.output
    assert "| Lamp 1 | 1 | big |" in result.output


@pytest.mark.asyncio
async def test_a_query_uses_every_row_and_is_shown(ask):
    sql = "select kind, count(*) as n, sum(price) as total from t1 group by kind order by kind"
    result = await ask([_source()], sql=sql)
    assert "| big | 75 | 5625 |" in result.output
    assert "| small | 75 | 5700 |" in result.output
    assert "prices.csv, t1 (page 1)" in result.output
    assert "Do not add up" in result.output
    one = await ask([_source()], sql="select count(*) from t1")
    assert "Do not add up" not in one.output
    assert (result.tool_call.code, result.tool_call.language) == (sql, "sql")


@pytest.mark.asyncio
async def test_a_long_result_says_that_it_is_cut(ask):
    result = await ask([_source()], sql="select * from t1")
    assert "Only the first 100 rows are shown" in result.output


@pytest.mark.asyncio
async def test_a_wrong_query_shows_the_columns_again(ask):
    result = await ask([_source()], sql="select cost from t1")
    assert not result.success
    assert "no such column: cost" in result.output and "kind (text)" in result.output


@pytest.mark.asyncio
async def test_the_document_is_chosen_by_name(ask):
    sources = [_source(), _source("Été.csv", "Name,Age\nAnn,30\nBob,40")]
    asked = await ask(sources)
    assert asked.success and "prices.csv" in asked.output and "Été.csv" in asked.output
    assert "Ann" in (await ask(sources, document="ete")).output
    assert "Lamp 1" in (await ask(sources, document=str(sources[0].id))).output
    unknown = await ask(sources, document="other.csv", sql="select 1 from t1")
    assert not unknown.success and 'called "other.csv"' in unknown.output


@pytest.mark.asyncio
async def test_a_result_cannot_break_its_table(ask):
    result = await ask([_source(text="Name,Age\na|b,30\nc,40")], sql="select name from t1")
    assert "| a\\|b |" in result.output


@pytest.mark.asyncio
async def test_no_document_with_a_table(ask):
    result = await ask([])
    assert result.success and "None of the documents" in result.output


@pytest.mark.asyncio
async def test_nothing_is_read_outside_the_chosen_documents(monkeypatch):
    # An empty choice means "no document", not "every document".
    monkeypatch.setattr(document_tables, "async_session_factory", None)
    assert await document_tables.readable_sources(str(uuid.uuid4()), []) == []


@pytest.mark.asyncio
async def test_files_of_a_temporary_chat_stay_in_that_chat(monkeypatch):
    monkeypatch.setattr(document_tables, "async_session_factory", None)

    def item(name, text, image=False):
        chunk = (uuid.uuid4(), SimpleNamespace(text=text))
        return SimpleNamespace(
            id=uuid.uuid4(), filename=name, data=text.encode(), image=image, chunks=[chunk]
        )

    table = "| A | B |\n| --- | --- |\n| x | 1 |\n| y | 2 |"
    chat = SimpleNamespace(
        visible_attachments=[
            item("a.csv", CSV),
            item("b.md", table),
            item("letter.txt", "Hello"),
            item("photo.png", table, image=True),
        ]
    )
    found = await document_tables.readable_sources(None, None, chat)
    assert [source.filename for source in found] == ["a.csv", "b.md"]
    only = [chat.visible_attachments[1].id]
    found = await document_tables.readable_sources(None, only, chat)
    assert [source.filename for source in found] == ["b.md"]
    (read,) = await document_tables.tables_of(found[0])
    assert read.rows == [["x", 1.0], ["y", 2.0]]
    # Read once, and kept with the file of the chat, nowhere else.
    monkeypatch.setattr(document_tables, "pages_of", None)
    assert (await document_tables.tables_of(found[0]))[0] is read
    assert not document_tables._cache


@pytest.mark.asyncio
async def test_the_tables_of_a_scan_in_a_temporary_chat_can_be_asked(monkeypatch):
    # The file itself has no text: only what was recognised when it was attached.
    async def read_pages(*_):
        table = "| Item | Price |\n| --- | --- |\n| Lamp | 40 |\n| Chair | 85 |"
        return [SimpleNamespace(page_number=2, text=table)]

    monkeypatch.setattr(temporary, "_read_pages", read_pages)
    chat = temporary.TemporaryChat(uuid.uuid4())
    scan = UploadFile(io.BytesIO(b"no text in here"), filename="scan.pdf")
    await chat.attach([(scan, False)], 0)
    (source,) = await document_tables.readable_sources(None, None, chat)
    assert await document_tables.pages_of(source) == [(2, chat.attachments[0].page_texts[0][1])]
    (table,) = await document_tables.tables_of(source)
    assert (table.pages, table.rows) == ((2, 2), [["Lamp", 40.0], ["Chair", 85.0]])


@pytest.mark.asyncio
async def test_a_query_that_finds_nothing_shows_the_values(ask):
    sheet = _source("masarif.csv", "النوع,المبلغ\nنقل,10\nإيجار,500\nنقل,30")
    for what in ("sum(المبلغ)", "count(*)", "المبلغ"):
        result = await ask([sheet], sql=f"select {what} from masarif where النوع = 'النقل'")
        assert "Values of النوع in t1: نقل, إيجار" in result.output
    found = await ask([sheet], sql="select sum(المبلغ) from masarif where النوع = 'نقل'")
    assert "| 40 |" in found.output and "Values of" not in found.output


@pytest.mark.asyncio
async def test_long_lists_of_values_are_not_shown(ask):
    result = await ask([_source()], sql="select price from t1 where product = 'x' and kind = 'y'")
    assert "Values of kind in t1: big, small" in result.output
    assert "Values of product" not in result.output


@pytest.mark.asyncio
async def test_a_table_without_the_answer_points_to_the_text(ask):
    assert "rag_search" in (await ask([_source()])).output
    assert "rag_search" in (await ask([_source()], sql="select office from t1")).output

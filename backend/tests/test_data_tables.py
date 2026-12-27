"""The tables of a document can be asked with SQL, with real numbers and dates."""

import io

import openpyxl
import pytest

from app.services.artifacts import excel_recalc
from app.services.documents import extraction
from app.services.documents.data_tables import MAX_RESULT_ROWS, query, tables_in

SHEET = """# Sheet: Sales
Sales of the year

Date,Product,Unit price,Order,Code
03/02/2025,Café,"1 250,50 €",3,007
15/02/2025,cafe,"40,00 €",,008
16/02/2025,Tea,n/a,2,009
Total,,"1 290,50 €",5,"""


def _ask(text, sql, name="a.xlsx"):
    return query(tables_in([(1, text)], name), sql).rows


def _column(cells, name="a.csv"):
    rows = "\n".join(f'row,"{cell}"' for cell in cells)
    (table,) = tables_in([(1, f"kind,value\n{rows}")], name)
    return table.columns[1], [row[1] for row in table.rows], table.notes


def test_a_sheet_becomes_a_table():
    (table,) = tables_in([(1, SHEET)], "a.xlsx")
    assert [(column.name, column.kind, column.unit) for column in table.columns] == [
        ("date", "date", ""),
        ("product", "text", ""),
        ("unit_price", "number", "€"),
        ("order_", "number", ""),
        ("code", "text", ""),
    ]
    assert table.rows[0] == ["2025-02-03", "Café", 1250.5, 3.0, "007"]


def test_the_total_of_the_document_is_not_added_again():
    assert _ask(SHEET, "select sum(unit_price), count(*) from t1") == [(1290.5, 3)]
    (table,) = tables_in([(1, SHEET)], "a.xlsx")
    assert any("total row" in note and "1 290,50" in note for note in table.notes)


def test_a_column_called_date_keeps_its_name():
    sql = "select count(date) from t1 where date >= '2025-02-10' and strftime('%m', date) = '02'"
    assert _ask(SHEET, sql) == [(2,)]


def test_accents_and_capitals_do_not_matter():
    assert _ask(SHEET, "select count(*) from t1 where product = 'CAFE'") == [(2,)]
    assert _ask(SHEET, "select count(*) from t1 where product like '%AFÉ%'") == [(2,)]
    assert _ask(SHEET, "select count(distinct product) from t1") == [(2,)]


@pytest.mark.parametrize(
    "cells,expected",
    [
        (["1,250.50", "3.5"], [1250.5, 3.5]),
        (["1.250,50", "3,5"], [1250.5, 3.5]),
        (["1,250", "12,300"], [1250, 12300]),
        (["0,250", "1,125"], [0.25, 1.125]),
        (["1.250.000", "2.500"], [1250000, 2500]),
        (["1'250.50", "2 000"], [1250.5, 2000]),
        (["(120)", "-5", "−7"], [-120, -5, -7]),
        (["40%", "12.5 %"], [40, 12.5]),
        (["$1,200", "$-3"], [1200, -3]),
        (["MAD 1,200", "MAD 30"], [1200, 30]),
    ],
)
def test_numbers_are_read_as_they_are_written(cells, expected):
    column, values, _ = _column(cells)
    assert (column.kind, values) == ("number", expected)


@pytest.mark.parametrize(
    "cells",
    [
        ["007", "012"],
        ["0612345678", "0698765432"],
        ["A1", "B2", "C3", "D4", "E5"],
        ["Room 1", "Room 2"],
    ],
)
def test_codes_stay_text(cells):
    column, values, _ = _column(cells)
    assert (column.kind, values) == ("text", cells)


def test_currencies_are_kept_apart():
    text = "name,price\na,10 EUR\nb,20 USD\nc,5 EUR"
    rows = _ask(text, "select price_unit, sum(price) from t1 group by 1 order by 1", "a.csv")
    assert rows == [("EUR", 15.0), ("USD", 20.0)]


def test_what_could_not_be_read_is_said():
    _, values, notes = _column(["1", "2", "3", "4", "about 30"])
    assert values[-1] is None
    assert any('"about 30"' in note for note in notes)


def test_dates():
    assert _column(["12/31/2024", "01/02/2025"])[1] == ["2024-12-31", "2025-01-02"]
    _, values, notes = _column(["03/02/2025", "2025-04-05"])
    assert values == ["2025-02-03", "2025-04-05"]
    assert any("day/month/year" in note for note in notes)


def test_a_table_over_several_pages_is_one():
    head = "| Name | Price |\n| --- | --- |\n"
    pages = [(1, f"Prices\n{head}| a | 1 |"), (2, f"{head}| b | 2 |"), (4, f"{head}| c | 4 |")]
    first, second = tables_in(pages, "a.pdf")
    assert (first.title, first.pages, len(first.rows)) == ("Prices", (1, 2), 2)
    assert second.pages == (4, 4)


def test_two_tables_on_a_sheet_and_notes_below():
    text = (
        "# Sheet: Budget\nSource,Month,Amount\nJob,May,10\nRent,May,20\n\n"
        "Kind,Month,Cost\nFood,May,5\nBus,May,6\n\nNotes: only the costs of one month"
    )
    income, costs = tables_in([(1, text)], "a.xlsx")
    assert [column.name for column in costs.columns] == ["kind", "month", "cost"]
    assert (len(income.rows), len(costs.rows)) == (2, 2)


def test_text_has_no_tables():
    assert tables_in([(1, "A letter, with commas.\nNothing more, really.")], "a.docx") == []


@pytest.mark.parametrize(
    "sql",
    [
        "drop table t1",
        "delete from t1",
        "insert into t1 values (1)",
        "attach database '/tmp/other.db' as other",
        "pragma table_info(t1)",
        "select 1; select 2",
        "select load_extension('x')",
        "select nothing from t1",
        "select zeroblob(900000000)",
        "",
    ],
)
def test_only_reading_queries_run(sql):
    with pytest.raises(ValueError):
        _ask(SHEET, sql)


def test_an_endless_query_is_stopped(monkeypatch):
    monkeypatch.setattr("app.services.documents.data_tables.MAX_SECONDS", 0.05)
    endless = "with recursive x(n) as (select 1 union all select n + 1 from x) select sum(n) from x"
    with pytest.raises(ValueError, match="longer"):
        _ask(SHEET, endless)


def test_long_results_are_cut():
    text = "name,price\n" + "\n".join(f"a{n},{n}" for n in range(MAX_RESULT_ROWS + 50))
    answer = query(tables_in([(1, text)], "a.csv"), "select * from t1")
    assert (len(answer.rows), answer.more) == (MAX_RESULT_ROWS, True)


def _workbook():
    book, data = openpyxl.Workbook(), io.BytesIO()
    book.active.append(["Product", "Price"])
    book.active.append(["Lamp", "=20*2"])
    book.save(data)
    return data.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("works", [True, False])
async def test_formulas_without_results_are_calculated(monkeypatch, works):
    async def calculate(path):
        if not works:
            return None
        results = {("Sheet", "B2"): 40}
        excel_recalc._save_results(path, results)
        return results

    monkeypatch.setattr(excel_recalc, "calculate", calculate)
    result, _ = await extraction.extract(_workbook(), "a.xlsx")
    assert ("Lamp,40" if works else "Lamp,=20*2") in result.pages[0].text


@pytest.mark.asyncio
async def test_a_workbook_with_results_is_not_calculated_again(monkeypatch):
    book, data = openpyxl.Workbook(), io.BytesIO()
    book.active.append(["Lamp", 40])
    book.save(data)
    monkeypatch.setattr(excel_recalc, "calculate", None)  # would fail when called
    assert await excel_recalc.with_results(data.getvalue()) == data.getvalue()


@pytest.mark.parametrize(
    "sql",
    [
        "select sum(unit_price) from sales",
        "select sum(unit_price) from Sales",
        'select sum("Unit price") from "Sales"',
        "select sum(`unit price`) from t1",
        "select sum([Unit Price]) from t1 where product <> 'Unit price'",
    ],
)
def test_the_names_of_the_document_work_too(sql):
    answer = query(tables_in([(1, SHEET)], "a.xlsx"), sql)
    assert (answer.rows, answer.tables) == ([(1290.5,)], ["t1"])


def test_a_wrong_name_in_quotes_is_an_error_not_a_zero():
    with pytest.raises(ValueError, match="no such column"):
        _ask(SHEET, 'select sum("Net price") from t1')


def test_a_title_that_two_tables_share_stands_for_none():
    sheet = "# Sheet: Budget\nKind,Cost\nFood,5\nBus,6\n\nJob,Pay\nA,1\nB,2"
    tables = tables_in([(1, sheet)], "a.xlsx")
    assert len(tables) == 2
    if tables[0].title == tables[1].title:
        with pytest.raises(ValueError, match="no such table"):
            query(tables, "select * from budget")


@pytest.mark.parametrize(
    "sql",
    [
        "select sum(المبلغ) from t1 where النوع = 'نقل'",
        "select sum(مبلغ) from t1 where نوع = 'نقل'",
        "select sum(`مبلغ`) as مجموع from t1 where \"النوع\" = 'نقل'",
    ],
)
def test_arabic_names_work_with_and_without_their_article(sql):
    text = "النوع,المبلغ\nنقل,10\nإيجار,500\nنقل,30"
    assert _ask(text, sql, "a.csv") == [(40,)]


@pytest.mark.parametrize("name", ["masarif", "Masarif", '"masarif.md"', "expenses"])
def test_the_file_name_stands_for_its_only_table(name):
    text = "## Expenses\n\n| Kind | Cost |\n| --- | --- |\n| Bus | 10 |\n| Food | 5 |"
    assert _ask(text, f"select sum(cost) from {name}", "masarif.md") == [(15,)]


def test_the_file_name_stands_for_none_of_two_tables():
    text = "| A | B |\n| --- | --- |\n| x | 1 |\n\ntext\n\n| C | D |\n| --- | --- |\n| y | 2 |"
    assert len(tables_in([(1, text)], "two.md")) == 2
    with pytest.raises(ValueError, match="no such table"):
        _ask(text, "select * from two", "two.md")

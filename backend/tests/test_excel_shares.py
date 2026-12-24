"""Share columns written with cells that are not added up."""

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice

SALES = [["Milk", 50, 60, 70, 180], ["Yogurt", 40, 50, 60, 150], ["Cheese", 30, 40, 200, 270]]


def table(formula, header="Part %", total="=F3", rows=SALES):
    return {
        "title": "Sales",
        "headers": ["Product", "Jan", "Feb", "Mar", "Total", header],
        "rows": [
            [*row, formula.format(row=number) if formula else None]
            for number, row in enumerate(rows, 3)
        ],
        "total_row": ["Total", None, None, None, "=SUM(E3:E5)", total],
    }


def normalized(source):
    spec = excel_gen._post_process_spec({"sheets": [{"name": "S", "tables": [source]}]})
    result = excel_gen._normalize_spec(spec)
    # Saved workbooks are normalized again when they are edited.
    assert excel_gen._normalize_spec(result) == result
    return result


def shares(spec):
    found = spec["sheets"][0]["tables"][0]
    return [row[5] for row in found["rows"]], found


@pytest.mark.parametrize(
    "formula",
    [
        "=B{row}:D{row}*100/300",
        "=B{row}:D{row}/300",
        "=(B{row}:D{row})/300*100",
        "=$B{row}:$D{row}/300",
    ],
)
@pytest.mark.parametrize("header", ["Part %", "Share", "% du total", "الحصة"])
def test_shares_use_the_total_of_the_table(formula, header):
    formulas, found = shares(normalized(table(formula, header)))
    assert formulas == [f"=SUM($B{row}:$D{row})/SUM($B$3:$D$5)" for row in (3, 4, 5)]
    assert found["number_formats"]["F"] == "0.0%"
    assert found["total_row"][5] == "=SUM(F3:F5)"


@pytest.mark.parametrize(
    "formula, header",
    [
        ("=B{row}:D{row}*100/300", "Growth %"),
        ("=B{row}:D{row}*100/300", "Marge %"),
        ("=B{row}:D{row}*100/300", "Bonus"),
        ("=B{row}:D{row}*1.2", "Part %"),
        ("=B3:D3/300", "Part %"),  # the first row in every row
        ("=A{row}:D{row}/300", "Part %"),  # not only numbers
        ("=E{row}/600", "Part %"),
        ("=SUM(B{row}:D{row})/600", "Part %"),
    ],
)
def test_other_formulas_are_left_alone(formula, header):
    formulas, _found = shares(normalized(table(formula, header)))
    assert formulas == [formula.format(row=row) for row in (3, 4, 5)]


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_calculated_shares(tmp_path, monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    path, warnings = tmp_path / "book.xlsx", []
    await excel_gen._build_checked(normalized(table("=B{row}:D{row}*100/300")), path, warnings)
    sheet = load_workbook(path, data_only=True)["S"]
    assert [round(sheet[f"F{row}"].value, 3) for row in (3, 4, 5, 6)] == [0.3, 0.25, 0.45, 1]
    assert warnings == []

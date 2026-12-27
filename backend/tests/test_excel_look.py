"""How a generated workbook looks: the same on every sheet, whoever wrote the spec."""

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen
from app.services.patterns.sales_tracker import build_spec as build_sales


def build(tmp_path, *sheets):
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(excel_gen._normalize_spec({"sheets": list(sheets)}), path)
    return load_workbook(path)


TITLE = {"cell": "A1", "text": "Orders", "bold": True, "font_size": 14}
TABLE = {
    "start_cell": "A3",
    "headers": ["Item", "Quantity", "Unit price"],
    "rows": [["Lamp", 4, 85.5], ["Chair", 2, 120]],
    "number_formats": {"B": "#,##0", "C": "#,##0.00"},
}


def test_one_font_and_no_gridlines(tmp_path):
    sheet = build(tmp_path, {"name": "S", "text_blocks": [TITLE], "tables": [TABLE]})["S"]
    assert {c.font.name for row in sheet for c in row if c.value is not None} == {"Calibri"}
    assert sheet.sheet_view.showGridLines is False


def test_headers_stand_over_their_numbers(tmp_path):
    sheet = build(tmp_path, {"name": "S", "text_blocks": [TITLE], "tables": [TABLE]})["S"]
    for row in (3, 4, 5):
        assert [cell.alignment.horizontal for cell in sheet[row]] == ["left", "right", "right"]


def test_arabic_sheets_are_mirrored(tmp_path):
    table = {**TABLE, "headers": ["المنتج", "الكمية", "السعر"]}
    sheet = build(tmp_path, {"name": "S", "tables": [table]})["S"]
    assert [cell.alignment.horizontal for cell in sheet[4]] == ["right", "left", "left"]


def test_title_band_covers_the_table(tmp_path):
    sheet = build(tmp_path, {"name": "S", "text_blocks": [TITLE], "tables": [TABLE]})["S"]
    assert all(cell.fill.start_color.rgb.endswith(excel_gen.NAVY) for cell in sheet[1])
    assert len(sheet[1]) == 3 and sheet["A1"].font.color.rgb.endswith("FFFFFF")


def test_neighbouring_numbers_keep_their_space_in_the_preview(tmp_path):
    """LibreOffice drops it when two cells next to each other have the same font."""
    sheet = build(tmp_path, {"name": "S", "tables": [TABLE]})["S"]
    assert sheet["B4"].font.color.rgb != sheet["C4"].font.color.rgb


@pytest.mark.parametrize("header", ["Quantity", "Responsibilities", "Average order value"])
def test_headers_are_never_cut(tmp_path, header):
    table = {"headers": [header], "rows": [[1]], "auto_filter": True}
    spec = {"name": "S", "column_widths": {"A": 6}, "tables": [table]}
    sheet = build(tmp_path, spec)["S"]
    assert sheet.column_dimensions["A"].width >= max(map(len, header.split())) + 4
    if " " in header:
        assert sheet.row_dimensions[1].height >= 2 * 14


def sales(**extra):
    sale = {"date": "2026-01-12", "product": "Lamp", "quantity": 4, "unit_price": 85}
    return build_sales({"sales": [{**sale, **extra}]})


def test_sales_columns_without_data_are_folded(tmp_path):
    spec = excel_gen._normalize_spec(sales())
    excel_gen._build_xlsx(spec, tmp_path / "s.xlsx")
    columns = load_workbook(tmp_path / "s.xlsx")["Sales"].column_dimensions
    hidden = {
        letter
        for letter, column in columns.items()
        if column.hidden
        for letter in map(excel_gen.get_column_letter, range(column.min, column.max + 1))
    }
    assert hidden == {"C", "D", "G", "I", "J"}


def test_sales_columns_with_data_stay_open():
    sheet = sales(channel="Shop", customer="Mia", unit_cost=50)["sheets"][1]
    assert sheet["name"] == "Sales" and "folded_columns" not in sheet


def test_second_chart_starts_below_the_first(tmp_path):
    spec = excel_gen._normalize_spec(sales())
    excel_gen._build_xlsx(spec, tmp_path / "s.xlsx")
    sheet = load_workbook(tmp_path / "s.xlsx")["Analysis"]
    first, second = (chart.anchor._from.row + 1 for chart in sheet._charts)
    between = sum(sheet.row_dimensions[r].height or 15 for r in range(first, second))
    assert between >= 8 / 2.54 * 72


def test_pie_can_name_its_slices_instead_of_a_legend(tmp_path):
    chart = {
        "type": "pie",
        "anchor": "E3",
        "categories_range": "S!A4:A5",
        "series": [{"values_range": "S!B4:B5"}],
        "label_slices": True,
    }
    spec = excel_gen._normalize_spec({"sheets": [{"name": "S", "tables": [TABLE], "charts": [chart]}]})
    assert spec["sheets"][0]["charts"][0]["label_slices"] is True
    excel_gen._build_xlsx(spec, tmp_path / "pie.xlsx")
    pie = load_workbook(tmp_path / "pie.xlsx")["S"]._charts[0]
    assert pie.legend is None and pie.dataLabels.showCatName and pie.dataLabels.showPercent

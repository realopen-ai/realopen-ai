"""Charts show negative values below zero and stay clear of the notes."""

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen, excel_recalc
from app.services.documents import libreoffice
from app.services.patterns import PATTERN_BUILDERS


def build(tmp_path, spec):
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(excel_gen._normalize_spec(spec), path)
    return path


def chart_book(tmp_path, kind, names=("Gain",), **sheet):
    table = {"start_cell": "A1", "headers": ["Item", *names]}
    table["rows"] = [["a", *[5] * len(names)], ["b", *[-3] * len(names)]]
    series = [{"name": n, "values_range": f"{c}2:{c}3"} for c, n in zip("BC", names)]
    chart = {"type": kind, "title": "T", "anchor": "D1", "categories_range": "A2:A3"}
    sheet = {"name": "S", "tables": [table], "charts": [{**chart, "series": series}], **sheet}
    return load_workbook(build(tmp_path, {"sheets": [sheet]}))["S"]


@pytest.mark.parametrize("kind", ["bar", "bar_h"])
def test_negative_bars_point_down(tmp_path, kind):
    chart = chart_book(tmp_path, kind)._charts[0]
    assert chart.series[0].invertIfNegative is False
    assert chart.x_axis.tickLblPos == "low"


def test_lines_are_straight_and_a_single_series_has_no_legend(tmp_path):
    single = chart_book(tmp_path, "line")._charts[0]
    assert not single.series[0].smooth and single.legend is None
    assert chart_book(tmp_path, "line", ("Gain", "Cost"))._charts[0].legend is not None


def test_pie_labels_are_readable(tmp_path):
    chart = chart_book(tmp_path, "pie")._charts[0]
    label = chart.dataLabels.txPr.p[0].pPr.defRPr
    assert label.solidFill.srgbClr == "FFFFFF" and chart.legend is not None
    assert len(set(excel_gen.CHART_SERIES_COLORS)) == 6


def test_notes_never_run_under_a_chart(tmp_path):
    sheet = chart_book(tmp_path, "bar", notes="A long explanation of the numbers. " * 8)
    # The chart starts in column D, next to the notes.
    assert all(area.max_col < 4 for area in sheet.merged_cells.ranges)


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_settled_rows_are_not_late(tmp_path, monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    invoice = {"customer": "A", "due_date": "2020-01-01", "amount": 100}
    invoices = [{**invoice, "paid_amount": 100}, {**invoice, "paid_amount": 10}]
    params = {"invoices": invoices, "as_of_date": "2020-01-11"}
    path = build(tmp_path, PATTERN_BUILDERS["receivables"](params))
    results = await excel_recalc.calculate(path)
    header = next(
        cell
        for row in load_workbook(path)["Receivables"]
        for cell in row
        if cell.value == "Days Overdue"
    )
    found = [results["Receivables", f"{header.column_letter}{header.row + i}"] for i in (1, 2)]
    assert found[0] == 0 and found[1] > 0

    tasks = [
        {"name": status, "start": "2020-01-01", "end": "2020-01-05", "status": status}
        for status in ("Completed", "Cancelled", "In Progress")
    ]
    path = build(tmp_path, PATTERN_BUILDERS["project_plan"]({"tasks": tasks}))
    results = await excel_recalc.calculate(path)
    sheet = load_workbook(path).worksheets[0]
    remaining = [results.get((sheet.title, f"F{row}")) for row in (6, 7, 8)]
    assert not remaining[0] and not remaining[1] and remaining[2] < 0
    overdue = next(
        row[0].row for row in sheet.iter_rows(max_col=1) if row[0].value == "Overdue Tasks"
    )
    assert results[sheet.title, f"B{overdue}"] == 1


def test_loan_summary_mixes_units(tmp_path):
    params = {"loan_amount": 20000, "annual_rate": 5, "years": 2, "currency": "EUR"}
    sheet = load_workbook(build(tmp_path, PATTERN_BUILDERS["amortization"](params)))["Summary"]
    formats = {row[0].value: row[1].number_format for row in sheet.iter_rows(max_col=2)}
    assert formats["Term (Months)"] == "0" and formats["Annual Interest Rate"] == "0.00%"
    assert "€" in formats["Loan Amount"]

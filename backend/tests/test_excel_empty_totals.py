"""Rows and formats that a small model adds to extracted values without any sense."""

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen


def build(tmp_path, **table):
    path = tmp_path / "book.xlsx"
    spec = {"sheets": [{"name": "Invoices", "tables": [{"start_cell": "A1", **table}]}]}
    excel_gen._build_xlsx(excel_gen._normalize_spec(spec), path)
    return load_workbook(path).active


ROWS = [["INV-7", "2025-03-04", 258.6], [5512, "2025-01-18", 1440.0], ["F-9", "2025-02-12", 5220.0]]


@pytest.mark.parametrize(
    "total",
    [
        ["Total", None, None],
        ["Total", "=SUM(B2:B4)", None],
        ["Count", "SUM", None],
        ["Total", "", ""],
    ],
)
def test_a_total_row_that_says_nothing_is_left_out(tmp_path, total):
    sheet = build(tmp_path, headers=["Number", "Date", "Total"], rows=ROWS, total_row=total)
    assert [cell.value for cell in sheet[5]] == [None, None, None]


@pytest.mark.parametrize(
    "total",
    [
        ["Total", None, "=SUM(C2:C4)"],
        ["Latest", "=MAX(B2:B4)", None],
        ["Total", None, 6918.6],
        ["Result", None, "to be checked"],
        ["=COUNTA(A2:A4)", None, None],
    ],
)
def test_other_total_rows_stay(tmp_path, total):
    sheet = build(tmp_path, headers=["Number", "Date", "Total"], rows=ROWS, total_row=total)
    assert sheet["A5"].value is not None


def test_invoice_numbers_are_not_shown_as_dates(tmp_path):
    formats = {"A": "yyyy-mm-dd", "B": "yyyy-mm-dd", "C": '#,##0.00 "DHy"'}
    sheet = build(tmp_path, headers=["Number", "Date", "Total"], rows=ROWS, number_formats=formats)
    assert sheet["A3"].value == 5512 and not sheet["A3"].is_date
    assert sheet["B3"].is_date and sheet["B3"].number_format == "yyyy-mm-dd"


def test_day_numbers_next_to_written_dates_stay_dates(tmp_path):
    sheet = build(
        tmp_path,
        headers=["Due", "Total"],
        rows=[[45750, 1], ["3 April 2025", 2], [None, 3]],
        number_formats={"A": "dd/mm/yyyy"},
    )
    assert sheet["A2"].is_date

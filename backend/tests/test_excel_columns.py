"""Text values, totals, charts and titles of generated workbooks."""

import json

import pytest
from openpyxl import load_workbook

from app.services.artifacts import excel_gen
from app.services.artifacts.excel_columns import can_be_summed, read_column

ROWS = [["Jan", 100], ["Feb", 200], ["Mar", 300]]


@pytest.mark.parametrize(
    "header, values, numbers, number_format",
    [
        ("Price", ["$1,250.00", "$900"], [1250.0, 900], '"$"#,##0.00'),
        ("Prix", ["1 250,50 €", "900 €"], [1250.5, 900], '#,##0.00 "€"'),
        ("Prix", ["1.250,50 €", "3,00 €"], [1250.5, 3.0], '#,##0.00 "€"'),
        ("Prix", ["250 MAD", "1\u202f300 MAD"], [250, 1300], '#,##0 "MAD"'),
        ("Growth", ["5.2%", "-3%", "N/A"], [0.052, -0.03, "N/A"], "0.0%"),
        ("Part", ["12,5 %", "7,5 %"], [0.125, 0.075], "0.0%"),
        ("Users", ["1,234", "2,000"], [1234, 2000], "#,##0"),
        ("Weight", ["1,9", "0,25"], [1.9, 0.25], None),
        ("Balance", ["-$500", "$-20"], [-500, -20], '"$"#,##0'),
    ],
)
def test_text_numbers_become_numbers(header, values, numbers, number_format):
    column = read_column(header, values)
    assert column.values == numbers
    assert column.number_format == number_format
    assert number_format is None or excel_gen.valid_number_format(number_format)


@pytest.mark.parametrize(
    "header, values",
    [
        ("Version", ["3.10", "20.10"]),
        ("Code postal", ["75001", "1000"]),
        ("Price", ["$1,250", "€900"]),  # one sum of two currencies is wrong
        ("Value", ["$1,250", "5%"]),
        ("Users", ["1,234"]),  # thousands or decimals
        ("Prix", ["1.250 €"]),
        ("Card", ["4111111111111111", "007"]),
        ("Note", ["=SUM(A1:A2)", "1,9 kg", "2025-06-01", "-", "."]),
    ],
)
def test_uncertain_values_stay_as_written(header, values):
    assert read_column(header, values).values == values


def test_sums_only_where_they_mean_something():
    assert can_be_summed("Units", [1, 2, 5])
    assert can_be_summed("Price", [3.5, 2])
    for header in ("Year", "Année", "السنة", "Unit price", "Prix unitaire", "Rate", "ID"):
        assert not can_be_summed(header, [2020, 2021])
    assert not can_be_summed("Nr", [1, 2, 3], first=True)
    assert not can_be_summed("Item", ["a", None, True])


def build(tmp_path, *sheets):
    spec = excel_gen._post_process_spec({"sheets": list(sheets)})
    errors, _warnings = excel_gen.validate_workbook_spec(spec)
    assert errors == []
    normalized = excel_gen._normalize_spec(spec)
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(normalized, path)
    # Saved workbooks are normalized again when they are edited.
    assert excel_gen._normalize_spec(normalized) == normalized
    return load_workbook(path)


def sheet(name="S", *, headers=("Month", "Sales"), rows=ROWS, charts=None, **table):
    result = {"name": name, "tables": [{"headers": list(headers), "rows": rows, **table}]}
    return {**result, "charts": charts} if charts else result


def test_values_formats_and_totals_reach_the_workbook(tmp_path):
    ws = build(
        tmp_path,
        sheet(
            headers=["Tool", "Year", "Version", "Price", "Growth"],
            rows=[["A", 2020, "3.10", "$1,250", "5%"], ["B", 2021, "3.9", "$900", "2%"]],
            total_row=["Total", None, None, None, None],
        ),
    )["S"]
    assert [c.value for c in ws[2]] == ["A", 2020, "3.10", 1250, 0.05]
    assert [c.value for c in ws[4]] == ["Total", None, None, "=SUM(D2:D3)", None]
    assert ws["D2"].number_format == ws["D4"].number_format == '"$"#,##0'
    assert ws["E2"].number_format == "0%"


@pytest.mark.parametrize("total", [True, {"sum_columns": ["E"]}, {"sum_columns": ["B"]}])
def test_table_away_from_column_a(tmp_path, total):
    ws = build(
        tmp_path,
        sheet(start_cell="D3", total_row=total, number_formats={"Sales": "0.00"}),
    )["S"]
    assert ws["E7"].value == "=SUM(E4:E6)"
    assert ws["E4"].number_format == "0.00"


@pytest.mark.parametrize("wrong", ["B1:B3", "B2:B3", "B2:B4", "B3:B5"])
def test_total_covers_every_row(tmp_path, wrong):
    ws = build(tmp_path, sheet(total_row=["Average", f"=AVERAGE({wrong})"]))["S"]
    assert ws["B5"].value == "=AVERAGE(B2:B4)"


def test_total_over_some_rows_or_another_table_is_kept(tmp_path):
    rows = [[f"m{i}", i] for i in range(8)]
    ws = build(
        tmp_path, sheet(rows=rows, total_row=["=SUM(G2:G8)", "=SUM(B2:B5)"])
    )["S"]
    assert [c.value for c in ws[10]] == ["=SUM(G2:G8)", "=SUM(B2:B5)"]


def test_unnamed_row_numbers_do_not_move_the_columns(tmp_path):
    rows = [[i + 1, *row] for i, row in enumerate(ROWS)]
    ws = build(tmp_path, sheet(rows=rows))["S"]
    assert [c.value for c in ws[2]] == ["Jan", 100]
    assert ws.max_column == 2


def test_values_without_a_header_are_kept(tmp_path):
    ws = build(tmp_path, sheet(rows=[["Jan", 100, "note"], ["Feb", 200, None]]))["S"]
    assert ws["C2"].value == "note"


def test_row_placeholders_in_data_rows(tmp_path):
    share = "=B{0}/SUM(B{{first_row}}:B{{last_row}})"
    ws = build(
        tmp_path,
        sheet(
            headers=["Month", "Sales", "Share"],
            rows=[["Jan", 100, share.format(2)], ["Feb", 200, share.format(3)]],
            fill_down={"rows": 2},
        ),
    )["S"]
    assert ws["C2"].value == "=B2/SUM(B$2:B$5)"
    assert ws["C5"].value == "=B5/SUM(B$2:B$5)"


def chart(values, categories=None):
    return {
        "type": "bar",
        "anchor": "E2",
        "categories_range": categories,
        "series": [{"values_range": values}],
    }


@pytest.mark.parametrize("rows", ["{first_row}:B{last_row}", "2:B5", "2:B4", "3:B6"])
def test_chart_covers_exactly_the_data_rows(tmp_path, rows):
    charts = [chart(f"S!B{rows}", "S!A{first_row}:A{last_row}")]
    ws = build(
        tmp_path, sheet(title="Sales", total_row=True, charts=charts)
    )["S"]
    series = ws._charts[0].series[0]
    assert series.val.numRef.f == "'S'!$B$3:$B$5"
    assert series.cat.numRef.f == "'S'!$A$3:$A$5"


def test_chart_uses_the_rows_of_the_sheet_it_reads(tmp_path):
    charts = [chart("Data!B{first_row}:B{last_row}")]
    view = sheet("View", headers=["x"], rows=[[1]], start_cell="A9", charts=charts)
    ws = build(tmp_path, sheet("Data"), view)["View"]
    assert ws._charts[0].series[0].val.numRef.f == "'Data'!$B$2:$B$4"


def test_title_never_replaces_the_table_above(tmp_path):
    first = sheet(rows=ROWS[:2], total_row=["Total", 300])
    first["tables"].append(
        {"start_cell": "A4", "title": "Second", "headers": ["m", "v"], "rows": ROWS[:1]}
    )
    ws = build(tmp_path, first)["S"]
    assert [c.value for c in ws[4]] == ["Total", 300]
    assert [c.value for c in ws[5]] == ["m", "v"]


def test_empty_extra_table_is_ignored(tmp_path):
    first = sheet()
    first["tables"].append({"start_cell": "A9", "headers": [], "rows": []})
    assert build(tmp_path, first)["S"].max_row == 4


def _workbook_with(headers, rows, total, tmp_path):
    table = {"start_cell": "A1", "headers": headers, "rows": rows, "total_row": total}
    spec = excel_gen._post_process_spec({"sheets": [{"name": "S", "tables": [table]}]})
    # Stored as JSON and read again when the user edits it.
    stored = json.loads(json.dumps(excel_gen._normalize_spec(spec)))
    excel_gen._build_xlsx(excel_gen._normalize_spec(stored), tmp_path / "a.xlsx")
    return load_workbook(tmp_path / "a.xlsx").worksheets[0]


@pytest.mark.parametrize("total", [True, ["Total", "=SUM(B2:B5)"], {"sum_columns": ["B"]}])
def test_amounts_in_several_currencies_are_numbers_without_a_sum(tmp_path, total):
    rows = [["A-1", "GBP 258.60"], ["F-2", "5 220,00 DH"], ["C-3", "1440"], ["D-4", "$1,234.50"]]
    sheet = _workbook_with(["Invoice", "Total"], rows, total, tmp_path)
    cells = [sheet.cell(row, 2) for row in range(2, 6)]
    assert [c.value for c in cells] == [258.6, 5220, 1440, 1234.5]
    assert [c.number_format for c in cells] == [
        '#,##0.00 "GBP"',
        '#,##0.00 "DH"',
        "#,##0.00",
        '"$"#,##0.00',
    ]
    assert sheet["B6"].value is None


def test_an_unclear_amount_keeps_a_mixed_column_as_text(tmp_path):
    sheet = _workbook_with(["Invoice", "Total"], [["A", "1,234 €"], ["B", "$5"]], None, tmp_path)
    assert [sheet["B2"].value, sheet["B3"].value] == ["1,234 €", "$5"]


def test_two_names_of_one_currency_are_added_up(tmp_path):
    rows = [["A", "5 220,00 DH"], ["B", "1440 درهم"]]
    sheet = _workbook_with(["Invoice", "Total"], rows, True, tmp_path)
    assert sheet["B3"].value == 1440 and sheet["B4"].value == "=SUM(B2:B3)"


@pytest.mark.parametrize(
    "currencies, money", [(("GBP", "DH"), None), (("DH", "DH"), "=SUM(B2:B3)")]
)
def test_a_currency_column_decides_whether_amounts_add_up(tmp_path, currencies, money):
    rows = [["A", 258.6, currencies[0], 2], ["B", 5220, currencies[1], 3]]
    headers = ["Invoice", "Total", "Currency", "Lamps"]
    sheet = _workbook_with(headers, rows, True, tmp_path)
    assert sheet["B4"].value == money and sheet["D4"].value == "=SUM(D2:D3)"


def _normalized(headers, rows, formats, **sheet):
    table = {"start_cell": "A1", "headers": headers, "rows": rows, "number_formats": formats}
    spec = {"sheets": [{"name": "S", "tables": [table], **sheet}]}
    return excel_gen._normalize_spec(spec)["sheets"][0]


def test_dates_are_not_shown_as_numbers():
    rows = [["2025-03-04", 5], ["2025-02-12", 6]]
    table = _normalized(["Date", "Total"], rows, {"A": "#,##0.00", "B": "0.00"})["tables"][0]
    assert table["cell_number_formats"] == {"0:0": "yyyy-mm-dd", "1:0": "yyyy-mm-dd"}
    assert table["number_formats"]["B"] == "0.00"
    kept = _normalized(["Month", "Total"], rows, {"A": "mmm yyyy"})["tables"][0]
    assert kept["cell_number_formats"] == {}


@pytest.mark.parametrize("number_format", ["#,##0", "#,"])
def test_invoice_numbers_have_no_thousands_separator(number_format):
    for header, rows in (("Invoice Number", [[5512], [5513]]), ("Doc", [["F-0098"], [5512]])):
        assert _normalized([header], rows, {"A": number_format})["tables"][0]["number_formats"] == {}
    kept = _normalized(["Number of units"], [[5512]], {"A": number_format})["tables"][0]
    assert kept["number_formats"] == {"A": number_format}


def test_a_dropdown_with_the_values_of_another_column_is_left_out():
    rows = [["a.txt", "Paid"], ["b.txt", "Open"]]
    lists = [
        {"range": "A2:A3", "values": ["Paid", "Open"]},
        {"range": "B2:B3", "values": ["paid", "Open", "Late"]},
        {"range": "C2:C3", "values": ["x"]},
    ]
    sheet = _normalized(["File", "State"], rows, {}, data_validation=lists)
    assert [entry["range"] for entry in sheet["data_validation"]] == ["B2:B3", "C2:C3"]


@pytest.mark.parametrize("header", ["Due date", "Date", "تاريخ", "Échéance"])
def test_dates_have_no_total(header):
    assert not can_be_summed(header, [432.0])
    assert can_be_summed("Paid to date", [432.0])

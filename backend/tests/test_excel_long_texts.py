"""Notes and long headings wrap under the tables instead of running past them."""

from openpyxl import load_workbook

from app.services.artifacts import excel_gen

NOTES = "Type a value in the white cells and the totals follow. " * 12


def build(tmp_path, **sheet):
    table = {
        "start_cell": "A3",
        "headers": ["Month", "Region", "Sales", "Costs", "Profit"],
        "rows": [["January", "North", 10, 5, 5], ["February", "South", 20, 8, 12]],
    }
    spec = excel_gen._normalize_spec({"sheets": [{"name": "S", "tables": [table], **sheet}]})
    path = tmp_path / "book.xlsx"
    excel_gen._build_xlsx(spec, path)
    return load_workbook(path)["S"]


def note(sheet):
    return next(c for c in sheet["A"] if str(c.value).startswith(("Notes:", "ملاحظات:")))


def area(sheet, cell):
    return next((a for a in sheet.merged_cells.ranges if cell.coordinate in a), None)


def test_notes_wrap_and_are_fully_visible(tmp_path):
    sheet = build(tmp_path, notes=NOTES)
    cell = note(sheet)
    merged = area(sheet, cell)
    assert cell.alignment.wrap_text and merged.min_row == merged.max_row == cell.row
    columns = [sheet.column_dimensions[c] for c in "ABCDEFGHIJKL"[: merged.max_col]]
    width = sum(column.width for column in columns)
    assert 50 <= width <= 130
    lines = sheet.row_dimensions[cell.row].height / 13.5
    assert lines * width * 1.1 >= len(cell.value)
    # The notes no longer decide how wide the first column is.
    assert sheet.column_dimensions["A"].width < 20


def test_short_notes_stay_on_one_line(tmp_path):
    sheet = build(tmp_path, notes="Amounts in euros.")
    assert area(sheet, note(sheet)) is None
    assert sheet.row_dimensions[note(sheet).row].height is None


def test_arabic_notes_and_line_breaks(tmp_path):
    sheet = build(tmp_path, notes="السطر الأول\nالسطر الثاني\nالسطر الثالث")
    assert note(sheet).alignment.wrap_text
    assert sheet.row_dimensions[note(sheet).row].height >= 40


def test_long_heading_wraps_but_labels_and_formulas_do_not(tmp_path):
    blocks = [
        {"cell": "A1", "text": "How sales and costs developed in every region " * 4},
        {"cell": "G5", "text": "Total"},
        {"cell": "H5", "text": "=SUM(C4:C5)+" + "+".join(["0"] * 200)},
    ]
    sheet = build(tmp_path, text_blocks=blocks)
    assert area(sheet, sheet["A1"]) and sheet["A1"].alignment.wrap_text
    assert sheet.row_dimensions[1].height > 30
    assert area(sheet, sheet["G5"]) is None and area(sheet, sheet["H5"]) is None


def test_long_heading_never_covers_the_cell_next_to_it(tmp_path):
    blocks = [{"cell": "A1", "text": "Sales " * 40}, {"cell": "C1", "text": "2026"}]
    sheet = build(tmp_path, text_blocks=blocks)
    assert sheet["C1"].value in ("2026", 2026)
    assert area(sheet, sheet["A1"]).max_col == 2


def test_arabic_texts_read_from_the_right(tmp_path):
    blocks = [{"cell": "A1", "text": "2026 — ميزانية", "italic": True}]
    sheet = build(tmp_path, notes="القيم مأخوذة من الجدول.", text_blocks=blocks)
    assert sheet["A1"].alignment.readingOrder == note(sheet).alignment.readingOrder == 2
    assert not sheet["A1"].font.italic and not note(sheet).font.italic
    assert not sheet["A3"].alignment.readingOrder
    assert note(build(tmp_path, notes="Amounts in euros.")).font.italic

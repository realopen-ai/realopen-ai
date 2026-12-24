"""Calculated results, formula corrections and reported errors."""

from datetime import date

import pytest
from openpyxl import Workbook, load_workbook

from app.services.artifacts import excel_gen, excel_recalc
from app.services.artifacts.excel_formulas import correct_formula
from app.services.documents import libreoffice


def spec(*rows, **table):
    table = {"headers": ["Item", "Units", "Amount"], "rows": list(rows), **table}
    parsed = excel_gen._post_process_spec({"sheets": [{"name": "S", "tables": [table]}]})
    return excel_gen._normalize_spec(parsed)


def test_results_are_saved_beside_the_formulas(tmp_path):
    path = tmp_path / "book.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.append([2, "=A1*2", '=A1&" <b>"', "=A1>1", "=DATE(2026,1,2)", "=1/0"])
    sheet["E1"].number_format = "yyyy-mm-dd"
    book.create_sheet("Second sheet")["B2"] = "=Sheet!A1"
    book.save(path)
    excel_recalc._save_results(
        path,
        {
            ("Sheet", "B1"): 4,
            ("Sheet", "C1"): "2 <b>",
            ("Sheet", "D1"): True,
            ("Sheet", "E1"): date(2026, 1, 2),
            ("Sheet", "F1"): "#DIV/0!",
            ("Second sheet", "B2"): 2,
        },
    )
    values = load_workbook(path, data_only=True)
    row = [c.value for c in values["Sheet"][1]]
    assert row[:4] == [2, 4, "2 <b>", True] and row[5] == "#DIV/0!"
    assert row[4].date() == date(2026, 1, 2)
    assert values["Second sheet"]["B2"].value == 2
    assert load_workbook(path)["Sheet"]["C1"].value == '=A1&" <b>"'
    assert [f.name for f in tmp_path.iterdir()] == ["book.xlsx"]


@pytest.mark.asyncio
async def test_without_libreoffice_the_file_is_unchanged(tmp_path):
    path, warnings = tmp_path / "book.xlsx", []
    await excel_gen._build_checked(spec(["a", 1, "=B2*2"]), path, warnings)
    assert load_workbook(path)["S"]["C2"].value == "=B2*2" and warnings == []


@pytest.mark.asyncio
async def test_formula_errors_are_reported(tmp_path, monkeypatch):
    async def calculate(path):
        return {("S", "B2"): 4, ("S", "C2"): "#NAME?", ("S", "C3"): "#DIV/0!"}

    monkeypatch.setattr(excel_gen, "calculate", calculate)
    warnings = []
    await excel_gen._build_checked(spec(["a", 1, 2]), tmp_path / "b.xlsx", warnings)
    assert len(warnings) == 1
    assert "2 formulas show an error" in warnings[0]
    assert "cell C2 of sheet 'S'" in warnings[0]


@pytest.mark.parametrize(
    "written, corrected",
    [
        ("=SOMME(B2:B5)", "=SUM(B2:B5)"),
        ('=SI(B2>0;"oui; SI(";NB.SI(B2:B5;">1"))', '=IF(B2>0,"oui; SI(",COUNTIF(B2:B5,">1"))'),
        ("=B2*Input!$B$2", "=B2*'Inputs'!$B$2"),
        ("=B2*'cost table'!B2", "=B2*'Cost_Table'!B2"),
        ("=Inputs!B2+'Cost_Table'!B2", "=Inputs!B2+'Cost_Table'!B2"),
        ("=Budget!B2", "=Budget!B2"),  # no sheet is close enough
        ("=SUM({1;2})", "=SUM({1;2})"),
        ('="Input!"&B2', '="Input!"&B2'),
    ],
)
def test_certain_mistakes_are_corrected(written, corrected):
    names = ["Inputs", "Cost_Table"]
    assert correct_formula(written, names) == corrected
    assert correct_formula(corrected, names) == corrected


@pytest.mark.parametrize(
    "formula, names",
    [
        ("=Sales2024!B2", ["Sales2025"]),
        ("=Sales2025C!B2", ["Sales2025A", "Sales2025B"]),
    ],
)
def test_similar_sheets_are_not_guessed(formula, names):
    assert correct_formula(formula, names) == formula


def test_corrections_reach_formulas_and_charts():
    table = {"headers": ["a", "b"], "rows": [["x", "=SOMME(B9:B12)"]]}
    chart = {"type": "bar", "series": [{"values_range": "'Monthly sale'!B2:B4"}]}
    sheet = {"name": "Monthly sales", "tables": [table], "charts": [chart]}
    out = excel_gen._normalize_spec({"sheets": [sheet]})["sheets"][0]
    assert out["tables"][0]["rows"][0][1] == "=SUM(B9:B12)"
    assert out["charts"][0]["series"][0]["values_range"] == "'Monthly sales'!B2:B4"


@pytest.mark.asyncio
@pytest.mark.skipif(not libreoffice.is_available(), reason="needs LibreOffice")
async def test_real_calculation(tmp_path, monkeypatch, excel_calculation):
    monkeypatch.setattr(excel_recalc, "convert_legacy_document", excel_calculation)
    path = tmp_path / "book.xlsx"
    built = spec(["a", 2, "=B2*10"], ["b", 3, "=NOPE(B3)"], total_row=True)
    excel_gen._build_xlsx(built, path)
    results = await excel_recalc.calculate(path)
    assert results["S", "C2"] == 20
    assert excel_recalc.is_error(results["S", "C3"])
    assert load_workbook(path, data_only=True)["S"]["C2"].value == 20


@pytest.mark.parametrize(
    "values,results,chart,fixed",
    [
        ((3350, 3000), {}, "bar", True),
        ((3350, "=B2-350"), {("Pay & tax", "B3"): 3000}, "bar_h", True),
        # Far apart, negative or unknown values, and lines, are left to the app.
        ((3350, 900), {}, "bar", False),
        ((-3350, -3000), {}, "bar", False),
        ((0, 0), {}, "bar", False),
        ((3350, "=B2-350"), {}, "bar", False),
        ((3350, 3000), {}, "line", False),
    ],
)
def test_bars_start_at_zero_when_values_are_close(tmp_path, values, results, chart, fixed):
    table = {"headers": ["Name", "Pay"], "rows": [["a", values[0]], ["b", values[1]]]}
    charts = [
        {"type": chart, "title": "Pay", "anchor": "E2", "categories_range": "A2:A3"}
        | {"series": [{"name": "Pay", "values_range": "B2:B3"}]}
    ]
    sheet = {"name": "Pay & tax", "tables": [table], "charts": charts}
    path = tmp_path / "book.xlsx"
    built = excel_gen._normalize_spec(excel_gen._post_process_spec({"sheets": [sheet]}))
    excel_gen._build_xlsx(built, path)
    before = path.read_bytes()
    excel_recalc.start_bars_at_zero(path, results)
    (drawn,) = load_workbook(path)["Pay & tax"]._charts
    assert drawn.y_axis.scaling.min == (0 if fixed else None)
    assert drawn.x_axis.scaling.min is None
    assert (path.read_bytes() == before) is not fixed

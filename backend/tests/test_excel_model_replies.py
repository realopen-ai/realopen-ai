"""Mistakes that small models make in workbook replies."""

from datetime import date

import pytest

from app.services.artifacts import excel_gen
from app.services.artifacts.excel_series import can_continue, next_label


def tables(*items, **sheet):
    spec = excel_gen._post_process_spec(
        {"sheets": [{"name": "S", "tables": list(items), **sheet}]}
    )
    errors, _warnings = excel_gen.validate_workbook_spec(spec)
    assert errors == []
    return excel_gen._normalize_spec(spec)["sheets"][0]


def test_rows_that_start_without_a_bracket():
    reply = (
        '{"sheets":[{"name":"S","tables":[{"headers":["Name","Units"],"rows":'
        '[["Widget A",120],"Widget B",85],"Widget C",-3],7,8]],"total_row":["Total",null]}]}]}'
    )
    spec = excel_gen._extract_json_object(reply)
    assert spec["sheets"][0]["tables"][0] == {
        "headers": ["Name", "Units"],
        "rows": [["Widget A", 120], ["Widget B", 85], ["Widget C", -3], [7, 8]],
        "total_row": ["Total", None],
    }


def test_number_format_without_quotes():
    reply = '{"sheets":[],"f":{"B":"0","C":#,##0.00,"D":#,##0}}'
    assert excel_gen._extract_json_object(reply) == {"sheets": [], "f": {"B": "0", "C": "#,##0.00", "D": "#,##0"}}


def test_sheet_written_inside_another_sheet():
    spec = {
        "sheets": [
            {
                "name": "Sales",
                "tables": [
                    {"headers": ["a"], "rows": [[1]]},
                    {"name": "Chart", "tables": [{"headers": ["b"], "rows": [[2]]}]},
                ],
            },
            {"name": "Notes", "tables": []},
        ]
    }
    sheets = excel_gen._post_process_spec(spec)["sheets"]
    assert [s["name"] for s in sheets] == ["Sales", "Chart", "Notes"]
    assert [len(s["tables"]) for s in sheets] == [1, 1, 0]


@pytest.mark.parametrize(
    "total, expected",
    [
        # One place too far to the left, and past the last row.
        (["Total", "=SUM(C2:C6)", "=SUM(D2:D6)"], ["Total", None, "=SUM(C2:C5)", "=SUM(D2:D5)"]),
        # Two totals of one column: the first is kept.
        (["Total", "=SUM(D2:D5)", "=AVERAGE(D2:D5)", None], ["Total", None, None, "=SUM(D2:D5)"]),
        # A sum of text shows 0, and the row is empty without it; a count is fine.
        (["Total", "=SUM(B2:B5)", None, None], None),
        (["Total", "=COUNTA(B2:B5)", None, None], ["Total", "=COUNTA(B2:B5)", None, None]),
        # Correct totals and other formulas stay where they are.
        (["Total", None, "=SUM(C2:C5)", "=C6*2"], ["Total", None, "=SUM(C2:C5)", "=C6*2"]),
    ],
)
def test_totals_stand_under_their_column(total, expected):
    rows = [[name, "x", 1, 2] for name in "abcd"]
    table = {"headers": ["Item", "Type", "Q1", "Q2"], "rows": rows, "total_row": total}
    # The shortcut for empty cells is not under test here.
    spec = {"sheets": [{"name": "S", "tables": [table]}]}
    assert excel_gen._normalize_spec(spec)["sheets"][0]["tables"][0].get("total_row") == expected


def test_a_list_of_items_is_never_copied_down():
    lines = [[1, "Consulting", 3, 450, "=C2*D2"], [2, "Licence", 1, 120, "=C3*D3"]]
    headers = ["No", "Description", "Quantity", "Price", "Total"]
    table = tables({"headers": headers, "rows": lines, "fill_down": {"rows": 10}})["tables"][0]
    assert table["fill_down"] is None
    months = [["Jan", 300, "=B2*2"], ["Feb", 315, "=B3*2"]]
    table = tables({"headers": ["M", "U", "R"], "rows": months, "fill_down": {"rows": 10}})
    assert table["tables"][0]["fill_down"]["rows"] == 10


@pytest.mark.parametrize(
    "rows, answer",
    [
        ([[1, "=A1"], [2, "=A2"]], True),
        ([["x", 5]], False),
        ([["x", 5], ["x", 5]], False),
        ([["Product A", 5], ["Product B", 6]], False),
        ([["Week 1", 5], ["Week 2", 6]], True),
        ([], False),
    ],
)
def test_can_continue(rows, answer):
    assert can_continue(rows) is answer


@pytest.mark.parametrize(
    "previous, value, steps, expected",
    [
        ("Jan", "Feb", 2, "Apr"),
        ("novembre", "décembre", 1, "janvier"),
        ("يناير", "فبراير", 1, "مارس"),
        ("Month 1", "Month 2", 3, "Month 5"),
        ("Q1", "Q1", 1, None),
        ("Rent", "Food", 1, None),
        (date(2026, 1, 31), date(2026, 3, 31), 1, date(2026, 5, 31)),
        (date(2026, 1, 1), date(2026, 2, 1), 2, date(2026, 4, 1)),
        (date(2026, 1, 1), date(2026, 1, 8), 1, date(2026, 1, 15)),
        (1, 2, 1, None),
    ],
)
def test_next_label(previous, value, steps, expected):
    assert next_label(previous, value, steps) == expected


def test_loose_formulas_never_replace_table_values():
    table = {"start_cell": "A1", "headers": ["No", "Total"], "rows": [[1, None], [2, "=A3"]]}
    formulas = [
        {"cell": cell, "formula": "=TODAY()"} for cell in ("A1", "A2", "B2", "B3", "D9")
    ]
    kept = tables(table, formulas=formulas)["formulas"]
    assert [cell for cell, _formula in kept] == ["B2", "B3", "D9"]


def test_dates_from_formulas_are_shown_as_dates():
    for formula in ("=TODAY()", "=DATE(2026,1,2)", "=EDATE(TODAY(),1)"):
        assert excel_gen._default_date_format(formula) == "yyyy-mm-dd"
    assert excel_gen._default_date_format("=TODAY()-A1") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_text, asks",
    [
        ("Break-even file with two sheets: Inputs and Projection", False),
        ("Un budget en 3 feuilles", False),
        ("Monthly budget: rent 900, food 400", True),
        ("Budget for 2 people, one sheet", True),
    ],
)
async def test_templates_respect_the_requested_sheets(monkeypatch, request_text, asks):
    calls = []

    async def classify(messages, **kwargs):
        calls.append(messages)
        return '{"pattern": "none"}'

    monkeypatch.setattr(excel_gen, "_call_llm", classify)
    assert await excel_gen._try_pattern_spec(request_text, "") is None
    assert bool(calls) is asks


def _rows(headers, rows):
    spec = {"sheets": [{"name": "Invoices", "tables": [{"headers": headers, "rows": rows}]}]}
    spec = excel_gen._post_process_spec(spec)
    return spec["sheets"][0]["tables"][0]["rows"], excel_gen.validate_workbook_spec(spec)[0]


def test_rows_with_named_values_become_rows():
    given = [
        {"Number": "A-1", "Due date": None, "Total": 258.6},
        {"total": 1440, " number ": "A-2"},
        ["A-3", "2025-04-03", 90],
    ]
    rows, errors = _rows(["Number", "Due date", "Total"], given)
    assert rows == [["A-1", None, 258.6], ["A-2", None, 1440], ["A-3", "2025-04-03", 90]]
    assert not errors


def test_one_flat_list_of_cells_becomes_rows():
    rows, errors = _rows(["Number", "Total"], ["A-1", 258.6, "A-2", None])
    assert rows == [["A-1", 258.6], ["A-2", None]]
    assert not errors


def test_rows_that_do_not_fit_the_headers_are_reported():
    for headers, given in (
        (["Number", "Total"], [{"Number": "A-1", "Amount": 5}]),  # a value would get lost
        (["Number", "Total"], [{"Total": 1, "total": 2}]),
        (["Total", "Total"], [{"Total": 1}]),
        (["Number", "Total"], ["A-1", 258.6, "A-2"]),
        (["Number", "Total"], ["A-1", ["A-2", 5]]),
        (["Number", "Total"], [["A-1", 5], ["A-2", 6], "A-3"]),
    ):
        rows, errors = _rows(headers, given)
        assert rows == given
        assert any("must be an array" in error for error in errors)


def _reply(rows, conditional=""):
    return (
        '{"sheets":[{"name":"Invoices","tables":[{"headers":["Number","Total"],'
        + rows
        + "}]"
        + (f',"conditional_formats":[{conditional}]' if conditional else "")
        + "}]}"
    )


@pytest.mark.parametrize("closing", ["", ","])  # the second one has to be repaired first
def test_every_row_counts_when_rows_stands_several_times(closing):
    text = _reply('"rows":["A-1",5],"rows":["A-2",6],"rows":[["A-3",7],["A-4",8]]' + closing)
    table = excel_gen._extract_json_object(text)["sheets"][0]["tables"][0]
    assert table["rows"] == [["A-1", 5], ["A-2", 6], ["A-3", 7], ["A-4", 8]]


@pytest.mark.parametrize(
    "given, meant",
    [
        ("equal_to", "equal"),
        ("greaterThan", "greater_than"),
        ("Less than or equal to", "less_than_or_equal"),
        (">=", "greater_than_or_equal"),
        ("not_equal", "not_equal"),
        ("looks like", "looks like"),
    ],
)
def test_other_names_of_operators(given, meant):
    rule = {"type": "cell_is", "operator": given, "value": 1}
    sheet = {"name": "S", "conditional_formats": [{"range": "A2:A5", "rules": [rule]}]}
    excel_gen._post_process_spec({"sheets": [sheet]})
    assert rule["operator"] == meant


@pytest.mark.asyncio
async def test_a_wrong_colour_rule_does_not_cost_the_workbook(monkeypatch):
    bad = '{"range":"A2:A3","rules":[{"type":"cell_is","operator":"looks like","value":1}]}'
    good = '{"range":"B2:B3","rules":[{"type":"cell_is","operator":">","value":1}]}'
    calls = []

    async def reply(messages, **_):
        calls.append(messages)
        return _reply('"rows":[["A-1",5]]', f"{bad},{good}")

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    notes = []
    spec = await excel_gen._generate_workbook_json("invoices", None, notes=notes)
    assert len(calls) == 2  # the model may correct it once
    assert spec["sheets"][0]["tables"][0]["rows"] == [["A-1", 5]]
    assert [c["range"] for c in spec["sheets"][0]["conditional_formats"]] == ["B2:B3"]
    assert notes == ["Some conditional formatting could not be applied."]


def test_a_list_of_invoices_is_not_made_into_one_invoice():
    build = excel_gen.PATTERN_BUILDERS["invoice"]
    items = [{"description": "Lamp", "quantity": 1, "unit_price": 40}]
    with pytest.raises(ValueError, match="several invoices"):
        build({"invoice_number": ["A-1", "A-2"], "items": items})
    assert "A-1" in str(build({"invoice_number": ["A-1"], "items": items}))


def test_cells_between_rows_and_two_rows_in_one():
    rows, errors = _rows(["Number", "Total"], [["A-1", 5], "A-2", 6, "A-3", 7, ["A-4", 8]])
    assert rows == [["A-1", 5], ["A-2", 6], ["A-3", 7], ["A-4", 8]] and not errors
    rows, _ = _rows(["Number", "Total"], [["A-1", 5], ["A-2", 6, "A-3", 7]])
    assert rows == [["A-1", 5], ["A-2", 6], ["A-3", 7]]
    # Every row is longer than the headers: these cells may belong together.
    wide = [["A-1", 5, "x", 1], ["A-2", 6, "y", 2]]
    assert _rows(["Number", "Total"], wide)[0] == wide
    longer = [["A-1", 5], ["A-2", 6, "note"]]
    assert _rows(["Number", "Total"], longer)[0] == longer


def test_only_the_last_brackets_are_missing():
    text = _reply('"rows":[["A-1",5],"A-2",6,"A-3",7]', '{"range":"B2:B3","rules":[]}')
    for missing in (1, 2, 3):
        spec = excel_gen._post_process_spec(excel_gen._extract_json_object(text[:-missing]))
        table = spec["sheets"][0]["tables"][0]
        assert table["rows"] == [["A-1", 5], ["A-2", 6], ["A-3", 7]]
    assert excel_gen._missing_closers('{"a":[1,{"b":"]"') == "}]}"
    for text in ('{"a":[1}', '{"a":"cut', '{"a":1}'):
        assert excel_gen._missing_closers(text) == ""


@pytest.mark.parametrize("header", ["Invoice number", "Numéro", "رقم الفاتورة"])
def test_numbers_that_are_names_are_not_added_up(header):
    table = {"headers": ["File", header, "Total"], "rows": [["a", "A-1", 5], ["b", 5512, 6]]}
    sheet = {"name": "S", "tables": [{**table, "total_row": ["Total", None, None]}]}
    excel_gen._post_process_spec({"sheets": [sheet]})
    assert sheet["tables"][0]["total_row"] == ["Total", None, "=SUM(C{first_row}:C{last_row})"]


def test_a_number_of_things_is_added_up():
    sheet = {"name": "S", "tables": [{"headers": ["Day", "Number of guests"]}]}
    sheet["tables"][0] |= {"rows": [["Mon", 4], ["Tue", 6]], "total_row": True}
    excel_gen._post_process_spec({"sheets": [sheet]})
    assert sheet["tables"][0]["total_row"] == ["Total", "=SUM(B{first_row}:B{last_row})"]


def _text_formulas(headers, rows):
    table = {"start_cell": "A2", "headers": headers, "rows": rows}
    return excel_gen._formulas_on_text({"sheets": [{"name": "S", "tables": [table]}]})


def test_formulas_that_calculate_with_names_are_found():
    headers = ["File", "Invoice", "Due date", "Total"]
    numbers = ["INV-1", "F-0098", 5512]
    rows = [["a.txt", n, "", f"=B{at}+C{at}"] for at, n in enumerate(numbers, 3)]
    problems = _text_formulas(headers, rows)
    assert len(problems) == 3 and "'Invoice'" in problems[0]
    assert not _text_formulas(["File", "Net", "Gross"], [["a.txt", "GBP 40.00", "=B3*1.2"]])
    fine = [["Lamp", 2, 40, "=B3*C3"], ["Chair", 3, "85.5", "=B4*C4"], ["Desk", 1, None, 9]]
    assert not _text_formulas(["Item", "Units", "Price", "Total"], fine)
    joined = [["Ada", "Brook", '=A3&" "&B3', "=LEN(A3)"]]
    assert not _text_formulas(["First", "Last", "Name", "Length"], joined)


@pytest.mark.asyncio
async def test_the_model_corrects_formulas_on_names(monkeypatch):
    replies = [_reply('"rows":[["INV-1","=A2+A3"]]'), _reply('"rows":[["INV-1",258.6]]')]
    asked = []

    async def reply(messages, **_):
        asked.append(messages[-1]["content"])
        return replies[len(asked) - 1]

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    spec = await excel_gen._generate_workbook_json("invoices", None)
    assert spec["sheets"][0]["tables"][0]["rows"] == [["INV-1", 258.6]]
    assert "calculates with the text column 'Number'" in asked[1]


@pytest.mark.asyncio
async def test_a_wrong_dropdown_list_does_not_cost_the_workbook(monkeypatch):
    lists = '{"range":"A2:A3","values":["5 220,00 DH","1"]},{"range":"B2:B3","values":["5","6"]}'
    text = _reply('"rows":[["A-1",5]]', '{"range":"A2:A3","rules":[]}')
    text = text[: -len("}]}")] + f',"data_validation":[{lists}]' + "}]}"

    async def reply(messages, **_):
        return text

    monkeypatch.setattr(excel_gen, "_call_llm", reply)
    notes = []
    sheet = (await excel_gen._generate_workbook_json("invoices", None, notes=notes))["sheets"][0]
    assert sheet["tables"][0]["rows"] == [["A-1", 5]]
    assert [entry["range"] for entry in sheet["data_validation"]] == ["B2:B3"]
    assert notes == ["Some conditional formatting and dropdown lists could not be applied."]


_GOOD = _reply('"rows":[["INV-1", 258.6], ["F-98", 5220.0], ["5512", 1440.0]],"zebra": true')


@pytest.mark.parametrize("edit", ["missing", "doubled"])
def test_one_slip_never_changes_a_cell(edit):
    want = [["INV-1", 258.6], ["F-98", 5220.0], ["5512", 1440.0]]
    read = 0
    places = [at for at, char in enumerate(_GOOD) if char in '[]{}",:']
    for at in places:
        text = _GOOD[:at] + (_GOOD[at + 1 :] if edit == "missing" else _GOOD[at] + _GOOD[at:])
        try:
            spec = excel_gen._post_process_spec(excel_gen._extract_json_object(text))
        except ValueError as error:
            assert "near" in str(error)
            continue
        assert "sheets" in spec  # never a part from its middle
        if not excel_gen.validate_workbook_spec(spec)[0]:
            assert spec["sheets"][0]["tables"][0]["rows"] == want, text
            read += 1
    assert read > len(places) * 0.7  # the others are reported, not guessed


def test_a_text_that_can_be_meant_in_two_ways_is_not_guessed():
    # Does the comma belong to the name or not?
    text = _GOOD.replace('"INV-1", 258.6', '"INV-1, 7, 258.6')
    with pytest.raises(ValueError, match="near"):
        excel_gen._extract_json_object(text)


@pytest.mark.parametrize(
    "rows",
    [
        '[["A-1",5],[["A-2",6],[["A-3",7]]',
        '[["A-1",5],"A-2",6],"A-3",7]',
        '["A-1",5],["A-2",6],["A-3",7]',
        '[["A-1",5],["A-2",6],["A-3",7]]]',
    ],
)
def test_wrong_brackets_around_rows(rows):
    for after in ("", ',"total_row":["Total",null],"zebra":true'):
        spec = excel_gen._post_process_spec(
            excel_gen._extract_json_object(_reply(f'"rows":{rows}{after}'))
        )
        table = spec["sheets"][0]["tables"][0]
        assert table["rows"] == [["A-1", 5], ["A-2", 6], ["A-3", 7]]
        assert table.get("zebra") is (True if after else None)


@pytest.mark.parametrize(
    "rows",
    [
        '[["A-1",5],[["A-2"],[["A-3",7]]',  # a cell is missing
        '[["A-1",5],[["A-2",6,9],[["A-3",7]]',
        '[["A-1",5],[["A-2",{"v":6}],[["A-3",7]]',
    ],
)
def test_rows_that_do_not_come_out_even_are_not_rebuilt(rows):
    text = _reply(f'"rows":{rows}')
    assert excel_gen._rebuild_row_brackets(text) == text


def test_a_sum_that_the_model_puts_under_names_is_left_out():
    rows = [["INV-1", 5], ["F-98", 6], [5512, 7]]
    table = {"headers": ["Invoice", "Total"], "rows": rows}
    table["total_row"] = ["=SUM(A2:A4)", "=SUM(B2:B4)"]
    excel_gen._post_process_spec({"sheets": [{"name": "S", "tables": [table]}]})
    assert table["total_row"] == [None, "=SUM(B2:B4)"]


def test_a_setting_in_two_parts():
    text = _reply(
        '"rows":[["A-1",5]],"number_formats":{"A":"0"},{"B":"0.00"},{"C":"@"},"zebra":true,'
        '"total_row":["null","null"]'
    )
    table = excel_gen._post_process_spec(excel_gen._extract_json_object(text))["sheets"][0][
        "tables"
    ][0]
    assert table["number_formats"] == {"A": "0", "B": "0.00", "C": "@"}
    assert table["rows"] == [["A-1", 5]] and table["zebra"] is True
    assert table["total_row"][0] is None

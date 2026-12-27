"""The look shared by the template workbooks: key numbers on top, charts beside the tables.

The templates only write tables, labels and formulas. This step moves the
summary figures into large boxes under the title, and every reference to a
moved cell with them, on any sheet.
"""

import re
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from openpyxl.utils import column_index_from_string, get_column_letter

from app.services.patterns.utils import key_number

# Built with their own layout.
_OWN_LAYOUT = {"budget", "invoice", "sales_tracker"}

# Figures shown on top as well, besides the ones that are already listed on the
# sheet: (sheet, rows of an "Item | Value" table or headers of a total row).
_KEY_NUMBERS = {
    "amortization": ("Amortization", ("Monthly Payment", "Total Paid", "Total Interest")),
    "cashflow_forecast": (
        "Forecast",
        ("Final Closing Balance", "Lowest Balance", "Net Change", "Average Monthly Net"),
    ),
    "net_worth": (
        "NetWorth",
        ("Net Worth", "Total Assets", "Total Liabilities", "Debt-to-Asset Ratio"),
    ),
    "expense_report": (
        "Expenses",
        ("Total Expenses", "Paid Personally (total)", "Net Due to Employee"),
    ),
    "subscription_tracker": (
        "Subscriptions",
        (
            "Total Monthly Spend (Active)",
            "Total Yearly Spend (Active)",
            "Next Renewal (Earliest)",
        ),
    ),
    "receivables": ("Receivables", ("Amount", "Paid", "Outstanding")),
    "payroll": ("Payroll", ("Gross Pay", "Tax", "Deductions", "Net Pay")),
}

# Bars that start above zero make small differences look large.
_NEVER_NEGATIVE = {
    "content_calendar",
    "gradebook",
    "inventory",
    "meal_planner",
    "payroll",
    "receivables",
    "sales_tracker",
    "shift_schedule",
    "subscription_tracker",
    "survey_results",
    "timesheet",
    "travel_planner",
}

_DEFAULT_WIDTH = 9.0  # characters, of a column that only holds key numbers
_MIN_LINE_WIDTH = 100  # of the key numbers, also over a narrow table
_MOST_KEY_NUMBERS = 10
_ROWS_PER_LINE = 3  # label, figure, empty row

_CELL_RE = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")
_REFERENCE_RE = re.compile(
    r"\"(?:[^\"]|\"\")*\"|"  # a text, kept as it is
    r"(?<![\w.$!'])((?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?"
    r"(\$?)([A-Z]{1,3})(\$?)(\d+)(?::(\$?)([A-Z]{1,3})(\$?)(\d+))?(?![\w(!.])"
)

Cell = Tuple[str, int]


def _cell(text: str) -> Cell:
    column, row = _CELL_RE.match(text).groups()
    return column, int(row)


class _Moves:
    """Where the cells of one sheet go."""

    def __init__(self, sheet: str, row: Callable[[int], int], cells: Dict[Cell, Cell]):
        self.sheet, self.row, self.cells = sheet, row, cells

    def cell(self, cell: Cell) -> Cell:
        return self.cells.get(cell) or (cell[0], self.row(cell[1]))

    def formula(self, text: str, own_sheet: bool) -> str:
        def moved(match: re.Match) -> str:
            sheet, d1, column, d2, row, d3, last_column, d4, last_row = match.groups()
            if not column:
                return match[0]
            named = sheet[:-1].strip("'") == self.sheet if sheet else own_sheet
            if not named:
                return match[0]
            if last_column and (column, row) == (last_column, last_row):  # "B10:B10"
                column, new_row = self.cell((column, int(row)))
                start = f"{d1}{column}{d2}{new_row}"
                return f"{sheet or ''}{start}:{d3}{column}{d4}{new_row}"
            if last_column:
                # A range keeps its shape: what is moved out of one is never lifted.
                first, last = self.row(int(row)), self.row(int(last_row))
                start = f"{d1}{column}{d2}{first}"
                return f"{sheet or ''}{start}:{d3}{last_column}{d4}{last}"
            column, new_row = self.cell((column, int(row)))
            return f"{sheet or ''}{d1}{column}{d2}{new_row}"

        return _REFERENCE_RE.sub(moved, text)


def _is_formula(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


def _apply(spec: dict, moves: _Moves) -> None:
    """Rewrite every cell and reference of the workbook."""

    def ranges(text: str) -> str:
        return moves.formula(text, True)

    for sheet in spec["sheets"]:
        own = sheet["name"] == moves.sheet

        def value(item: Any, own: bool = own) -> Any:
            return moves.formula(item, own) if _is_formula(item) else item

        for block in sheet.get("text_blocks") or []:
            block["text"] = value(block["text"])
            if own:
                column, row = moves.cell(_cell(block["cell"]))
                block["cell"] = f"{column}{row}"
        for table in sheet.get("tables") or []:
            table["rows"] = [[value(item) for item in row] for row in table["rows"]]
            if table.get("total_row"):
                table["total_row"] = [value(item) for item in table["total_row"]]
            if own:
                table["start_cell"] = ranges(table["start_cell"])
        sheet["formulas"] = [
            (ranges(cell) if own else cell, value(formula))
            for cell, formula in sheet.get("formulas") or []
        ]
        for chart in sheet.get("charts") or []:
            for holder, key in [(chart, "categories_range")] + [
                (series, "values_range") for series in chart["series"]
            ]:
                if holder.get(key):
                    holder[key] = moves.formula(holder[key], own)
            if own:
                chart["anchor"] = ranges(chart["anchor"])
        for entry in sheet.get("conditional_formats") or []:
            if own:
                entry["range"] = ranges(entry["range"])
            for rule in entry["rules"]:
                texts = rule.get("value")
                if isinstance(texts, str) and rule["type"] == "formula" or _is_formula(texts):
                    rule["value"] = moves.formula(texts, own)
        for entry in sheet.get("data_validation") or []:
            if own:
                entry["range"] = ranges(entry["range"])
            if entry.get("source_range"):
                entry["source_range"] = moves.formula(entry["source_range"], own)
        if own:
            if sheet.get("freeze_panes"):
                sheet["freeze_panes"] = ranges(sheet["freeze_panes"])
            if sheet.get("merged_cells"):
                sheet["merged_cells"] = [ranges(area) for area in sheet["merged_cells"]]
            if sheet.get("protect"):
                areas = sheet["protect"].get("unlocked") or []
                sheet["protect"]["unlocked"] = [ranges(area) for area in areas]


def _blocks_by_row(sheet: dict) -> Dict[int, Dict[str, dict]]:
    rows: Dict[int, Dict[str, dict]] = {}
    for block in sheet.get("text_blocks") or []:
        column, row = _cell(block["cell"])
        rows.setdefault(row, {})[column] = block
    return rows


def _table_rows(table: dict) -> Tuple[int, int]:
    """First data row and total row (or the row below the table)."""
    first = _cell(table["start_cell"])[1] + 1 + bool(table.get("title"))
    filled = (table.get("fill_down") or {}).get("rows") or 0
    return first, first + len(table["rows"]) + filled


def _pairs(sheet: dict) -> Dict[int, Tuple[dict, dict]]:
    """Rows that hold a label in A and its value in B, and nothing else."""
    taken = set()
    for table in sheet.get("tables") or []:
        taken |= set(range(_cell(table["start_cell"])[1], _table_rows(table)[1] + 1))
    return {
        row: (blocks["A"], blocks["B"])
        for row, blocks in _blocks_by_row(sheet).items()
        if set(blocks) == {"A", "B"} and row > 1 and row not in taken
        if not _is_formula(blocks["A"]["text"]) and not blocks["A"].get("fill")
    }


def _summary_rows(pairs: Dict[int, Tuple[dict, dict]]) -> List[int]:
    """The longest list of figures that are all calculated."""
    best: List[int] = []
    run: List[int] = []
    for row in sorted(pairs):
        run = run + [row] if run and row == run[-1] + 1 else [row]
        if not _is_formula(pairs[row][1]["text"]):
            run = []
        best = max(best, run, key=len)
    return best if 2 <= len(best) <= _MOST_KEY_NUMBERS else []


def _used_in_ranges(spec: dict, name: str, rows: List[int]) -> bool:
    """Whether a range covers the figures: they could not be moved apart."""
    found = False

    def look(value: Any, own: bool) -> None:
        nonlocal found
        if isinstance(value, dict):
            for item in value.values():
                look(item, own)
        elif isinstance(value, (list, tuple)):
            for item in value:
                look(item, own)
        elif isinstance(value, str):
            for match in _REFERENCE_RE.finditer(value):
                sheet, _, column, _, row, _, last_column, _, last_row = match.groups()
                here = sheet[:-1].strip("'") == name if sheet else own
                single = (column, row) == (last_column, last_row)
                if last_column and not single and here and column <= "B":
                    found |= any(int(row) <= r <= int(last_row) for r in rows)

    for sheet in spec["sheets"]:
        look({**sheet, "protect": None}, sheet["name"] == name)
    return found


def _listed_elsewhere(spec: dict, sheet: dict, labels: Tuple[str, ...]) -> List[Tuple]:
    """(label, formula, number format) of figures that a table already works out."""
    found = []
    sheets = [sheet] + [other for other in spec["sheets"] if other is not sheet]
    for label in labels:
        for other in sheets:
            place = _find_figure(other, label)
            if place:
                cell, number_format = place
                name = "" if other is sheet else f"{other['name']}!"
                found.append((label, f"={name}{cell}", number_format))
                break
    return found


def _find_figure(sheet: dict, label: str) -> Optional[Tuple[str, Optional[str]]]:
    for table in sheet.get("tables") or []:
        start = column_index_from_string(_cell(table["start_cell"])[0])
        first, total = _table_rows(table)
        formats = table.get("number_formats") or {}
        if len(table["headers"]) == 2:
            for index, row in enumerate(table["rows"]):
                if row[0] == label:
                    letter = get_column_letter(start + 1)
                    own = (table.get("row_number_formats") or {}).get(index)
                    own = (table.get("cell_number_formats") or {}).get(f"{index}:1", own)
                    return f"{letter}{first + index}", own or formats.get(letter)
        elif table.get("total_row") and label in table["headers"]:
            letter = get_column_letter(start + table["headers"].index(label))
            return f"{letter}{total}", formats.get(letter)
    return None


def _width(sheet: dict, column: int) -> float:
    return (sheet.get("column_widths") or {}).get(get_column_letter(column), _DEFAULT_WIDTH)


def _last_column(sheet: dict) -> int:
    """The last column of the tables and lists."""
    ends = [
        column_index_from_string(_cell(table["start_cell"])[0]) + len(table["headers"]) - 1
        for table in sheet.get("tables") or []
    ]
    return max(ends + [2 if _pairs(sheet) else 1])


def _places(sheet: dict, labels: List[str]) -> List[List[Tuple[int, int]]]:
    """Per line, the first column and the number of columns of each key number."""
    line_width = max(
        _MIN_LINE_WIDTH, sum(_width(sheet, c) for c in range(1, _last_column(sheet) + 1))
    )
    for line_count in range(1, len(labels) + 1):
        per_line = -(-len(labels) // line_count)  # as many on every line
        if per_line > 6:
            continue
        lines, fits = [], True
        for start in range(0, len(labels), per_line):
            column, used, line = 1, 0.0, []
            for label in labels[start : start + per_line]:
                first, width = column, 0.0
                while width < max(16.0, len(label) * 0.95 + 2):
                    width += _width(sheet, column)
                    column += 1
                used += width
                line.append((first, column - first))
            fits = fits and used <= line_width
            lines.append(line)
        if fits or per_line == 1:
            return lines
    return []


def _put_key_numbers_on_top(spec: dict, sheet: dict, extra: List[Tuple]) -> None:
    pairs = _pairs(sheet)
    rows = _summary_rows(pairs)
    if rows and _used_in_ranges(spec, sheet["name"], rows):
        rows = []
    figures = [
        (pairs[row][0]["text"], pairs[row][1]["text"], pairs[row][1].get("number_format"))
        for row in rows
    ]
    count = len(figures)
    figures += [figure for figure in extra if figure[0] not in {f[0] for f in figures}]
    if not figures:
        return
    blocks = _blocks_by_row(sheet)
    removed: Set[int] = set(rows)
    if rows and set(blocks.get(rows[0] - 1, {})) == {"A"}:
        heading = blocks[rows[0] - 1]["A"]
        if rows[0] - 1 > 2 and heading["bold"]:
            removed.add(rows[0] - 1)  # the boxes need no heading
    top = _first_free_row(sheet, removed)
    if removed and min(removed) > top and max(removed) + 1 not in blocks:
        removed.add(max(removed) + 1)  # the empty row below the list

    lines = _places(sheet, [figure[0] for figure in figures])
    added = len(lines) * _ROWS_PER_LINE
    moved_blocks = {id(block) for row in rows for block in pairs[row]}
    moved_blocks |= {
        id(block) for row in removed - set(rows) for block in blocks.get(row, {}).values()
    }
    sheet["text_blocks"] = [b for b in sheet["text_blocks"] if id(b) not in moved_blocks]

    boxes, cells = [], {}
    places = [
        (top + index * _ROWS_PER_LINE, *place) for index, line in enumerate(lines) for place in line
    ]
    for index, (row, column, span) in enumerate(places):
        letter = get_column_letter(column)
        boxes.append((f"{letter}{row}", span))
        if index < count:
            cells[("B", rows[index])] = (letter, row + 1)

    def new_row(row: int) -> int:
        if row < top:
            return row
        return row + added - sum(1 for gone in removed if gone < row)

    moves = _Moves(sheet["name"], new_row, cells)
    _apply(spec, moves)
    for (cell, span), (label, formula, number_format) in zip(boxes, figures):
        formula = moves.formula(formula, True)
        # Written here, so completed as the converter expects it.
        for block in key_number(cell, label, formula, number_format, span):
            sheet["text_blocks"].append(
                {"bold": False, "italic": False, "wrap": False, "font_size": 11.0, **block}
            )
    if len(lines) > 1 or top + added > 9:
        # The header would take half the screen with it.
        sheet.pop("freeze_panes", None)
        sheet["no_freeze"] = True


def _first_free_row(sheet: dict, removed: Set[int]) -> int:
    """Below the title, its explanation and one or two facts such as a period."""
    pairs = _pairs(sheet)
    row = 4 if 2 in _blocks_by_row(sheet) and 3 not in pairs else 3
    facts = row
    while facts in pairs and facts not in removed:
        facts += 1
    if facts == row or facts - row > 2:
        return row
    return facts + 1


def _insert_rows(spec: dict, sheet: dict, before: int, count: int = 1) -> None:
    _apply(
        spec, _Moves(sheet["name"], lambda row: row + count if row >= before else row, {})
    )


def _line_up_charts(sheet: dict) -> None:
    """Charts in one column, right beside the tables, the first one level with them."""
    charts = sheet.get("charts") or []
    if not charts:
        return
    last = _last_column(sheet)
    starts = [_cell(table["start_cell"])[1] for table in sheet.get("tables") or []]
    starts += list(_pairs(sheet))
    boxes = [_cell(b["cell"])[1] for b in sheet["text_blocks"] if b.get("fill")]
    top = max(boxes) + 2 if boxes else min(starts, default=3)
    column = last + 2 if starts else 4  # the notes go on its left
    if starts:
        sheet.setdefault("column_widths", {})[get_column_letter(last + 1)] = 3.0
    charts[0]["anchor"] = f"{get_column_letter(column)}{max(top, 3)}"
    for chart in charts[1:]:
        chart["anchor"] = charts[0]["anchor"]
        chart["below_previous"] = True


def _style_lists(sheet: dict) -> None:
    pairs = _pairs(sheet)
    for row, (label, value) in pairs.items():
        alone = row - 1 not in pairs and row + 1 not in pairs
        label["line"] = value["line"] = True
        value["align"] = "left" if alone else "right"


def _style_headings(sheet: dict) -> None:
    for block in sheet.get("text_blocks") or []:
        if block["bold"] and block.get("font_color") == "C9A227" and not block.get("fill"):
            block["font_color"], block["font_size"] = "16304F", 13.0


def _has_negatives(spec: dict) -> bool:
    rows = [row for sheet in spec["sheets"] for t in sheet.get("tables") or [] for row in t["rows"]]
    return any(isinstance(value, (int, float)) and value < 0 for row in rows for value in row)


def _add_title(spec: dict, sheet: dict) -> None:
    blocks = _blocks_by_row(sheet)
    title = blocks.get(1, {}).get("A")
    if title and title["bold"]:
        title["font_size"] = max(title["font_size"], 14.0)
    elif 1 not in blocks:
        first = _blocks_by_row(spec["sheets"][0]).get(1, {}).get("A")
        tables = [_cell(table["start_cell"])[1] for table in sheet.get("tables") or []]
        if first and min(tables, default=1) > 1:
            sheet.setdefault("text_blocks", []).append({**first, "font_size": 14.0})


def arrange(spec: dict, pattern: str) -> dict:
    """A normalized template spec in the shared layout."""
    if pattern in _NEVER_NEGATIVE or pattern == "kpi_report" and not _has_negatives(spec):
        for sheet in spec["sheets"]:
            for chart in sheet.get("charts") or []:
                chart["from_zero"] = chart["type"] in ("bar", "bar_h")
    if pattern in _OWN_LAYOUT:
        return spec
    extra_sheet, extra_labels = _KEY_NUMBERS.get(pattern, ("", ()))
    for sheet in spec["sheets"]:
        if sheet.get("hidden"):
            continue
        _add_title(spec, sheet)
        if 2 in _pairs(sheet):
            _insert_rows(spec, sheet, 2)
        extra = []
        if sheet["name"] == extra_sheet:
            extra = _listed_elsewhere(spec, sheet, extra_labels)
        _put_key_numbers_on_top(spec, sheet, extra)
        _style_lists(sheet)
        _style_headings(sheet)
        _line_up_charts(sheet)
        first_table = min(
            (_cell(table["start_cell"])[1] for table in sheet.get("tables") or []), default=0
        )
        if first_table > 6 and not sheet.get("freeze_panes"):
            sheet["no_freeze"] = True
    return spec

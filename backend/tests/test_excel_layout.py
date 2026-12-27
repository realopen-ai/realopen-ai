"""The shared look of the templates: figures on top, and nothing loses its place."""

import copy
import re

import pytest
from openpyxl.utils import column_index_from_string

from app.services.artifacts.excel_layout import arrange
from tests.test_excel_translate import CASES, spec_of

IDS = [f"{pattern}-{number}" for number, (pattern, _) in enumerate(CASES)]
CELL = re.compile(r"\$?([A-Z]+)\$?(\d+)")
# Words about how the file was made, and formulas or cells written out in a sentence.
JARGON = re.compile(
    r"template|assistant|the request|\blive\b|COUNTIF|SUMIF|TODAY\(|hidden|helper|"
    r"build time|documentation|scaffold|\b[A-Z]\d\b",
    re.I,
)


@pytest.fixture(params=CASES, ids=IDS)
def before_and_after(request):
    pattern, params = request.param
    spec = spec_of(pattern, copy.deepcopy(params))
    return copy.deepcopy(spec), arrange(spec, pattern)


def ranges(sheet):
    for rule in sheet.get("conditional_formats") or []:
        yield "colour", rule["range"]
    for rule in sheet.get("data_validation") or []:
        yield "list", rule["range"]
    protect = sheet.get("protect")
    for unlocked in protect.get("unlocked_ranges", []) if isinstance(protect, dict) else []:
        yield "unlocked", unlocked


def places(sheet):
    """Each range by the table column it covers, not by its address."""
    found = []
    for kind, text in ranges(sheet):
        cells = [(c, int(r)) for c, r in CELL.findall(text)]
        (column, first), last = cells[0], cells[-1][1]
        header = None
        for table in sheet.get("tables") or []:
            start, row = CELL.match(table["start_cell"]).groups()
            offset = column_index_from_string(column) - column_index_from_string(start)
            inside = int(row) < first <= int(row) + len(table["rows"]) + 1
            if inside and 0 <= offset < len(table["headers"]):
                header = (table["headers"][offset], first - int(row))
        if header:
            found.append((kind, header, last - first))
    return sorted(found, key=str)


def test_colours_lists_and_locks_follow_their_cells(before_and_after):
    before, after = ({s["name"]: places(s) for s in spec["sheets"]} for spec in before_and_after)
    assert before == after


def test_charts_leave_the_key_numbers_free(before_and_after):
    for sheet in before_and_after[1]["sheets"]:
        boxes = [
            int(CELL.match(block["cell"])[2])
            for block in sheet.get("text_blocks") or []
            if block.get("fill")
        ]
        if sheet.get("charts") and boxes:
            assert all(int(CELL.match(c["anchor"])[2]) > max(boxes) for c in sheet["charts"])


def test_explanations_are_short_and_plain(before_and_after):
    for sheet in before_and_after[1]["sheets"]:
        notes = sheet.get("notes") or ""
        assert len(notes) <= 260 and not JARGON.search(notes), notes
        for block in sheet.get("text_blocks") or []:
            if block.get("italic") and not str(block["text"]).startswith("="):
                assert not JARGON.search(block["text"]), block["text"]

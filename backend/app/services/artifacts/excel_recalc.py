"""Calculate the formulas of a workbook that was just written.

openpyxl writes formulas without their results. LibreOffice calculates them, so
that broken formulas are found before the user opens the file, and the results
are saved in it for readers that do not calculate, such as document search.
"""

from __future__ import annotations

import asyncio
import io
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, unescape

from openpyxl import load_workbook
from openpyxl.utils.cell import range_to_tuple
from openpyxl.utils.datetime import to_excel

from app.services.documents.libreoffice import convert_legacy_document

Cell = Tuple[str, str]  # sheet name, coordinate

_FORMULA_CELL_RE = re.compile(
    r'<c r="([A-Z]+\d+)"((?: s="\d+")?)(?: t="\w+")?><f>(.*?)</f><v\s*(?:/>|></v>)</c>',
    re.DOTALL,
)
_CHART_VALUES_RE = re.compile(r"<val><numRef><f>(.*?)</f>")
_VALUE_AXIS_RE = re.compile(r'(<valAx>.*?<orientation val="\w+"/>)(?=</scaling>)')
_ERROR_RE = re.compile(r"^(?:#(?:REF!|NAME\?|VALUE!|DIV/0!|N/A|NUM!|NULL!)|Err:\d+)$")


def is_error(value: Any) -> bool:
    return isinstance(value, str) and bool(_ERROR_RE.match(value))


def _formulas(path: Path) -> List[Cell]:
    workbook = load_workbook(path)
    return [
        (sheet.title, cell.coordinate)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.data_type == "f" and isinstance(cell.value, str)
    ]


def _results(path: Path, cells) -> Dict[Cell, Any]:
    workbook = load_workbook(path, data_only=True)
    return {(sheet, cell): workbook[sheet][cell].value for sheet, cell in cells}


def _cell_xml(value: Any) -> Tuple[str, str]:
    """A calculated value → (cell type, stored text)."""
    if isinstance(value, bool):
        return "b", str(int(value))
    if isinstance(value, (date, datetime, time, timedelta)):
        value = to_excel(value)
    if isinstance(value, (int, float)):
        return "n", repr(value)
    return "e" if is_error(value) else "str", escape(str(value))


def _rewrite(path: Path, change: Callable[[str, bytes], bytes]) -> None:
    """Replace a workbook by a copy whose inner files went through *change*."""
    target = path.with_name(f"{path.stem}-values.xlsx")
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(
            target, "w", zipfile.ZIP_DEFLATED
        ) as output:
            for item in source.infolist():
                output.writestr(item, change(item.filename, source.read(item)))
        load_workbook(target).close()
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)


def _save_results(path: Path, results: Dict[Cell, Any]) -> None:
    """Put the results next to their formulas; nothing else in the file changes."""
    names = load_workbook(path, read_only=True).sheetnames
    # openpyxl numbers the sheet files in workbook order.
    files = {f"xl/worksheets/sheet{i}.xml": name for i, name in enumerate(names, 1)}

    def change(filename: str, data: bytes) -> bytes:
        sheet = files.get(filename)
        if not sheet:
            return data

        def add(m: "re.Match") -> str:
            value = results.get((sheet, m[1]))
            if value is None:
                return m[0]
            kind, text = _cell_xml(value)
            return f'<c r="{m[1]}"{m[2]} t="{kind}"><f>{m[3]}</f><v>{text}</v></c>'

        return _FORMULA_CELL_RE.sub(add, data.decode("utf-8")).encode("utf-8")

    _rewrite(path, change)


def start_bars_at_zero(path: Path, results: Dict[Cell, Any]) -> None:
    """Keep the length of bars in proportion to their values.

    Spreadsheet apps cut the axis when all values are close together, so that
    3,350 looks three times 3,000. Other charts are left to the app: a fixed
    minimum would hide values that become negative after an edit.
    """
    with zipfile.ZipFile(path) as file:
        charts = {
            name: file.read(name).decode("utf-8")
            for name in file.namelist()
            if name.startswith("xl/charts/chart")
        }
    charts = {name: xml for name, xml in charts.items() if "<barChart>" in xml}
    if not charts:
        return
    workbook = load_workbook(path)

    def close_together(xml: str) -> bool:
        values = []
        for reference in _CHART_VALUES_RE.findall(xml):
            sheet, (left, top, right, bottom) = range_to_tuple(unescape(reference))
            for row in workbook[sheet].iter_rows(top, bottom, left, right):
                for cell in row:
                    value = results.get((sheet, cell.coordinate), cell.value)
                    if value in (None, ""):
                        continue
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        return False
                    values.append(value)
        return bool(values) and 0 < 0.8 * max(values) <= min(values)

    changed = {
        name: _VALUE_AXIS_RE.sub(r'\1<min val="0"/>', xml).encode("utf-8")
        for name, xml in charts.items()
        if close_together(xml)
    }
    if changed:
        _rewrite(path, lambda filename, data: changed.get(filename, data))


def _lacks_results(data: bytes) -> bool:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return any(
            _FORMULA_CELL_RE.search(archive.read(name).decode("utf-8", errors="replace"))
            for name in archive.namelist()
            if name.startswith("xl/worksheets/") and name.endswith(".xml")
        )


async def with_results(data: bytes) -> bytes:
    """The workbook with the results of its formulas, for a file that was saved without.

    Some programs write formulas only. The same bytes come back when nothing is
    missing or LibreOffice is not there.
    """
    if not await asyncio.to_thread(_lacks_results, data):
        return data
    with tempfile.TemporaryDirectory(prefix="excel_read_") as directory:
        path = Path(directory) / "workbook.xlsx"
        await asyncio.to_thread(path.write_bytes, data)
        if not await calculate(path):
            return data
        return await asyncio.to_thread(path.read_bytes)


async def calculate(path: Path) -> Optional[Dict[Cell, Any]]:
    """Calculate a workbook and save the results in it.

    Returns the result of every formula cell, or None when they cannot be
    calculated (LibreOffice is missing or failed). The file then
    stays as it was; Excel calculates it when it is opened.
    """
    formulas = await asyncio.to_thread(_formulas, path)
    if not formulas:
        return {}
    directory = Path(tempfile.mkdtemp(prefix="excel_calc_"))
    try:
        converted = await convert_legacy_document(path, "xlsx", directory)
        if converted is None:
            return None
        results = await asyncio.to_thread(_results, converted, formulas)
        await asyncio.to_thread(_save_results, path, results)
        return results
    except Exception as e:  # noqa: BLE001 — the workbook itself is fine
        print(f"[excel_recalc] results not available: {e!r}", flush=True)
        return None
    finally:
        shutil.rmtree(directory, ignore_errors=True)

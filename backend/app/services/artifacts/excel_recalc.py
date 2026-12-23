"""Calculate the formulas of a workbook that was just written.

openpyxl writes formulas without their results. LibreOffice calculates them, so
that broken formulas are found before the user opens the file, and the results
are saved in it for readers that do not calculate, such as document search.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.utils.datetime import to_excel

from app.services.documents.libreoffice import convert_legacy_document

Cell = Tuple[str, str]  # sheet name, coordinate

_FORMULA_CELL_RE = re.compile(
    r'<c r="([A-Z]+\d+)"((?: s="\d+")?)(?: t="\w+")?><f>(.*?)</f><v\s*(?:/>|></v>)</c>',
    re.DOTALL,
)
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


def _save_results(path: Path, results: Dict[Cell, Any]) -> None:
    """Put the results next to their formulas; nothing else in the file changes."""
    names = load_workbook(path, read_only=True).sheetnames
    # openpyxl numbers the sheet files in workbook order.
    files = {f"xl/worksheets/sheet{i}.xml": name for i, name in enumerate(names, 1)}
    target = path.with_name(f"{path.stem}-values.xlsx")
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(
            target, "w", zipfile.ZIP_DEFLATED
        ) as output:
            for item in source.infolist():
                data = source.read(item)
                if sheet := files.get(item.filename):

                    def add(m: "re.Match") -> str:
                        value = results.get((sheet, m[1]))
                        if value is None:
                            return m[0]
                        kind, text = _cell_xml(value)
                        return f'<c r="{m[1]}"{m[2]} t="{kind}"><f>{m[3]}</f><v>{text}</v></c>'

                    data = _FORMULA_CELL_RE.sub(add, data.decode("utf-8")).encode("utf-8")
                output.writestr(item, data)
        load_workbook(target).close()
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)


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

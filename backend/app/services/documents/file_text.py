"""Read the whole text of uploaded text, Word, Excel and PowerPoint files."""

from __future__ import annotations

import codecs
import csv
import datetime
import io
import logging
import re
import zipfile
from typing import Any, Callable, Iterable, Iterator, List, Optional

from lxml import etree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
# Never let a file name another file to read.
_XML = etree.XMLParser(resolve_entities=False, no_network=True)

_ARABIC_WORD_RE = re.compile(r"[\u0620-\u064a]{3,}")


logger = logging.getLogger(__name__)


def _optional(read: Callable[[], Iterable[str]]) -> List[str]:
    """Extra parts of a file: a damaged one must not lose the rest of the text."""
    lines: List[str] = []
    try:
        for line in read():
            lines.append(line)
    except Exception as error:
        logger.warning("part of a file could not be read: %s", error)
    return lines


def _address(link: Optional[str], text: str) -> str:
    """The web address behind a text that does not show it."""
    return f" ({link})" if link and link.startswith("http") and link not in text else ""


# ── Text files ───────────────────────────────────────────────────────


def decode_text(buf: bytes) -> str:
    """Decode UTF-8, UTF-16, and the Western and Arabic encodings of Windows."""
    if buf.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return buf.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        # The last character can be incomplete when a long file was cut.
        return codecs.getincrementaldecoder("utf-8-sig")().decode(buf)
    except UnicodeDecodeError:
        pass
    # One damaged letter must not turn all the others into gibberish.
    text = buf.decode("utf-8-sig", errors="replace")
    damaged = text.count("\ufffd")
    if sum(char > "\x7f" for char in text) - damaged > 2 * damaged:
        return text
    # French letters are the same in both, but Arabic words only appear in the Arabic one.
    arabic = buf.decode("cp1256", errors="replace")
    if len(_ARABIC_WORD_RE.findall(arabic)) >= 2:
        return arabic
    try:
        return buf.decode("cp1252")
    except UnicodeDecodeError:
        return buf.decode("latin-1")


# ── Excel ────────────────────────────────────────────────────────────


_MAX_EMPTY_ROWS = 100
# "[$€-40C]" and "[$MAD]" name a currency, "[$-409]" only a language.
_CURRENCY_RE = re.compile(r"\[\$([^\]\-]+)[^\]]*\]|(?<!\[)([$€£¥₹])")


def _cell_text(cell: Any, formula: Any) -> str:
    value = cell.value
    if value is None:
        # A formula whose result was never saved: show what it calculates.
        return formula if isinstance(formula, str) and formula.startswith("=") else ""
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        return value.date().isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "%" in (cell.number_format or ""):
            return f"{round(value * 100, 6):g}%"
        shown = (cell.number_format or "").split(";")[0]
        if isinstance(value, int) and re.fullmatch(r"0{2,}", shown):
            return f"{value:0{len(shown)}d}"  # a code such as 00123
        currency = _CURRENCY_RE.search(shown)
        if currency:
            return f"{value} {currency[1] or currency[2]}"
        return str(value)
    return re.sub(r"\s*\n\s*", " ", str(value))


def _has_formulas(buf: bytes) -> bool:
    with zipfile.ZipFile(io.BytesIO(buf)) as archive:
        return any(
            re.search(rb"<(?:\w+:)?f[ >/]", archive.read(name))
            for name in archive.namelist()
            if name.startswith("xl/worksheets/") and name.endswith(".xml")
        )


def workbook_pages(buf: bytes) -> List[str]:
    """Each sheet as CSV text, with its comments."""
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(buf), data_only=True)
    formulas = openpyxl.load_workbook(io.BytesIO(buf)) if _has_formulas(buf) else book
    pages = []
    for name in book.sheetnames:
        sheet, source = book[name], formulas[name]
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        comments = []
        if hasattr(sheet, "iter_rows"):  # not a sheet with only a chart
            rows: dict = {}
            # Only the cells in the file: one far from the others would make
            # millions of empty ones.
            for (row, column), cell in sorted(sheet._cells.items(), key=lambda item: item[0]):
                text = _cell_text(cell, source.cell(row, column).value)
                if text:
                    if cell.hyperlink:
                        text += _address(cell.hyperlink.target, text)
                    rows.setdefault(row, {})[column] = text
                if cell.comment:
                    comments.append(
                        f"[Comment on {cell.coordinate}] {' '.join(cell.comment.text.split())}"
                    )
            last = 0
            for row, cells in rows.items():
                out.write("\n" * min(row - last - 1, _MAX_EMPTY_ROWS))
                writer.writerow([cells.get(column, "") for column in range(1, max(cells) + 1)])
                last = row
        # Formatted but empty cells leave long tails of commas.
        lines = [line.rstrip(",") for line in out.getvalue().split("\n")]
        while lines and lines[-1] in ("", '""'):
            lines.pop()
        pages.append("\n".join([f"# Sheet: {name}", *lines, *comments]))
    return pages


# ── Word ─────────────────────────────────────────────────────────────


def _inside(node: Any, stop: Any, *tags: str) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not stop:
        if parent.tag in tags:
            return True
        parent = parent.getparent()
    return False


def _word_paragraph(paragraph: Any, part: Any) -> str:
    """The visible text of a paragraph: deleted text and text boxes are left out."""
    text: List[str] = []
    links: dict = {}
    for node in paragraph.iter(
        f"{_W}t",
        f"{_M}t",
        f"{_W}tab",
        f"{_W}br",
        f"{_W}cr",
        f"{_W}noBreakHyphen",
        f"{_W}footnoteReference",
        f"{_W}endnoteReference",
    ):
        if _inside(node, paragraph, f"{_W}moveFrom", f"{_W}txbxContent", _FALLBACK, f"{_W}pPr"):
            continue
        if node.tag in (f"{_W}t", f"{_M}t"):
            text.append(node.text or "")
            link = next(node.iterancestors(f"{_W}hyperlink"), None)
            if link is not None:
                links[link] = len(text)
        elif node.tag == f"{_W}footnoteReference":
            text.append(f"[^{node.get(f'{_W}id')}]")
        elif node.tag == f"{_W}endnoteReference":
            # Footnotes and endnotes are both counted from 1.
            text.append(f"[^e{node.get(f'{_W}id')}]")
        else:
            text.append({f"{_W}tab": "\t", f"{_W}noBreakHyphen": "-"}.get(node.tag, "\n"))
    for link, end in reversed(links.items()):
        relation = part.rels.get(link.get(f"{_R}id")) if part is not None else None
        address = relation.target_ref if relation is not None and relation.is_external else ""
        if address.startswith("http") and address not in "".join(text):
            text.insert(end, f" ({address})")
    return "".join(text)


def _boxes(paragraph: Any) -> Iterator[Any]:
    for box in paragraph.iter(f"{_W}txbxContent"):
        if not _inside(box, paragraph, _FALLBACK, f"{_W}txbxContent"):
            yield box


def _paragraphs(container: Any) -> Iterator[Any]:
    """All paragraphs inside, without the second copy Word keeps of each text box."""
    for paragraph in container.iter(f"{_W}p"):
        if not _inside(paragraph, container, _FALLBACK):
            yield paragraph


def _cell_lines(cell: Any, part: Any) -> str:
    texts = [_word_paragraph(paragraph, part) for paragraph in _paragraphs(cell)]
    return " ".join(" ".join(texts).split())


def _word_table(table: Any, part: Any) -> Iterator[str]:
    first = True
    for row in table.iter(f"{_W}tr"):
        if next(row.iterancestors(f"{_W}tbl")) is not table:
            continue  # the row of a table inside a cell, written with that cell
        cells = []
        for cell in row.iter(f"{_W}tc"):
            if next(cell.iterancestors(f"{_W}tr")) is not row:
                continue
            cells.append(_cell_lines(cell, part).replace("|", "\\|"))
            span = cell.find(f"{_W}tcPr/{_W}gridSpan")
            if span is not None and (span.get(f"{_W}val") or "").isdigit():
                cells += [""] * min(int(span.get(f"{_W}val")) - 1, 60)
        yield "| " + " | ".join(cells) + " |"
        if first:
            yield "| " + " | ".join("---" for _ in cells) + " |"
            first = False


def _word_blocks(container: Any, part: Any, styles: dict) -> Iterator[str]:
    for block in container.iterchildren():
        if block.tag == f"{_W}p":
            properties = block.find(f"{_W}pPr")
            style = properties.find(f"{_W}pStyle") if properties is not None else None
            name = styles.get(style.get(f"{_W}val"), "") if style is not None else ""
            heading = re.match(r"heading (\d+)", name, re.IGNORECASE)
            text = _word_paragraph(block, part)
            if heading:
                text = "#" * min(6, int(heading[1])) + " " + text
            elif text.strip() and (
                name.lower().startswith("list")
                or (properties is not None and properties.find(f"{_W}numPr") is not None)
            ):
                level = properties.find(f"{_W}numPr/{_W}ilvl")
                depth = int(level.get(f"{_W}val") or 0) if level is not None else 0
                text = "  " * min(depth, 8) + "- " + text
            yield text
            for box in _boxes(block):
                yield from _word_blocks(box, part, styles)
        elif block.tag == f"{_W}tbl":
            yield from _word_table(block, part)
        elif block.tag == f"{_W}sdt":
            content = block.find(f"{_W}sdtContent")
            if content is not None:
                yield from _word_blocks(content, part, styles)
        elif block.tag in (f"{_W}ins", f"{_W}moveTo", f"{_W}customXml"):
            yield from _word_blocks(block, part, styles)


def _page_text(document: Any, names: tuple) -> List[str]:
    """Texts of the headers or footers, once each and without bare page numbers."""
    found: List[str] = []
    for section in document.sections:
        for name in names:
            area = getattr(section, name)
            if area.is_linked_to_previous:
                continue
            text = " ".join(
                " ".join(_word_paragraph(p, area.part) for p in _paragraphs(area._element)).split()
            )
            if re.search(r"[^\W\d_]", text) and text not in found:
                found.append(text)
    return found


def _footnotes(document: Any) -> Iterator[str]:
    for relation in document.part.rels.values():
        if not relation.reltype.endswith(("/footnotes", "/endnotes")):
            continue
        mark = "e" if relation.reltype.endswith("/endnotes") else ""
        part = relation.target_part
        root = etree.fromstring(part.blob, _XML)
        for note in root.iterchildren():
            if note.get(f"{_W}type"):
                continue  # the lines that separate notes from the text
            text = " ".join(_word_paragraph(p, None) for p in note.iter(f"{_W}p")).strip()
            if text:
                yield f"[^{mark}{note.get(f'{_W}id')}]: {text}"


def _comments(document: Any) -> Iterator[str]:
    for comment in document.comments:
        text = " ".join(comment.text.split())
        if text:
            yield f"[Comment by {comment.author or '?'}] {text}"


def word_text(document: Any) -> str:
    """The text of a Word document in reading order."""
    styles = {style.style_id: style.name or "" for style in document.styles}
    top = _optional(lambda: _page_text(document, ("first_page_header", "header")))
    bottom = _optional(lambda: _page_text(document, ("first_page_footer", "footer")))
    return "\n".join(
        [
            *(f"[Header] {text}" for text in top),
            *_word_blocks(document.element.body, document.part, styles),
            *_optional(lambda: _footnotes(document)),
            *_optional(lambda: _comments(document)),
            *(f"[Footer] {text}" for text in bottom),
        ]
    )


# ── PowerPoint ───────────────────────────────────────────────────────


def _chart_lines(chart: Any) -> Iterator[str]:
    title = chart.chart_title.text_frame.text if chart.has_title else ""
    yield f"[Chart] {title}".strip()
    for plot in chart.plots:
        names = [str(name) for name in plot.categories]
        series = list(plot.series)
        if not names:
            for item in series:
                yield f"{item.name}: " + ", ".join(str(value) for value in item.values)
            continue
        yield " | ".join(["", *(str(item.name) for item in series)]).strip()
        for index, name in enumerate(names):
            values = [item.values[index] if index < len(item.values) else None for item in series]
            yield " | ".join([name, *("" if value is None else str(value) for value in values)])


def _shapes_lines(shapes: Any, part: Any) -> Iterator[str]:
    for shape in shapes:
        yield from _optional(lambda: _shape_lines(shape, part))


def _shape_lines(shape: Any, part: Any) -> Iterator[str]:
    if hasattr(shape, "shapes"):  # a group
        yield from _shapes_lines(shape.shapes, part)
    elif getattr(shape, "has_text_frame", False):
        for paragraph in shape.text_frame.paragraphs:
            text = paragraph.text.replace("\v", " ")
            if text.strip():
                links = dict.fromkeys(run.hyperlink.address for run in paragraph.runs)
                yield text + "".join(_address(link, text) for link in links)
    elif getattr(shape, "has_table", False):
        for row in shape.table.rows:
            yield " | ".join(" ".join(cell.text.split()) for cell in row.cells)
    elif getattr(shape, "has_chart", False):
        yield from _chart_lines(shape.chart)
    else:
        yield from _diagram_lines(shape, part)


def _diagram_lines(shape: Any, part: Any) -> Iterator[str]:
    """The words of a SmartArt drawing, kept in a file of their own."""
    for node in shape._element.iter():
        target: Optional[str] = node.get(f"{_R}dm") if isinstance(node.tag, str) else None
        if not target:
            continue
        root = etree.fromstring(part.related_part(target).blob, _XML)
        for paragraph in root.iter(f"{_A}p"):
            text = "".join(piece.text or "" for piece in paragraph.iter(f"{_A}t"))
            if text.strip():
                yield text


def slide_text(slide: Any) -> str:
    # Shapes are stored from back to front, so the title can come last.
    title = slide.shapes.title
    first = title.shape_id if title is not None else None
    shapes = sorted(slide.shapes, key=lambda shape: shape.shape_id != first)
    return "\n".join(_shapes_lines(shapes, slide.part))

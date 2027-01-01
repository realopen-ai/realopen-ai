"""Uploaded files are read completely, whatever part of the file holds the text."""

import io

import pytest
from docx import Document
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl import Workbook
from openpyxl.comments import Comment
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.opc.package import Part as SlidePart
from pptx.opc.packuri import PackURI as SlidePackURI

from app.services.documents import file_text
from app.services.documents.file_text import decode_text
from app.services.documents.rendering import _read_text_bytes
from app.services.documents.formats import extract_content


def _text(source, name: str, page: int = 0) -> str:
    out = io.BytesIO()
    source.save(out)
    return extract_content(out.getvalue(), name).pages[page].text


@pytest.mark.parametrize(
    "text,encoding",
    [
        ("Déjà vu — 5 €", "utf-8"),
        ("Déjà vu", "utf-8-sig"),
        ("Déjà vu", "utf-16"),
        ("Élodie paie 5 € — d’accord", "cp1252"),
        ("الاسم,المبلغ\nسارة,3", "cp1256"),
        ("ÉTÉ À PARIS, ÇA VA", "cp1252"),
    ],
)
def test_text_encodings(text, encoding):
    assert decode_text(text.encode(encoding)) == text


def test_a_long_file_cut_inside_a_letter_keeps_its_accents():
    text = _read_text_bytes(("a" + "é" * 300_000).encode())
    assert text == "a" + "é" * 199_999


def _paragraph(xml: str):
    return parse_xml(f"<w:p {nsdecls('w')}>{xml}</w:p>")


def test_word_parts_are_read_in_order():
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Contract 42"
    document.sections[0].footer.paragraphs[0].text = "3"
    document.add_heading("Terms", 1)
    document.add_paragraph("First", style="List Bullet")
    body = document.element.body
    last = body.sectPr
    last.addprevious(
        parse_xml(
            f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p><w:r><w:t>Form field</w:t></w:r></w:p>"
            "</w:sdtContent></w:sdt>"
        )
    )
    last.addprevious(
        _paragraph(
            "<w:r><w:t>Paid </w:t></w:r><w:ins><w:r><w:t>monthly</w:t></w:r></w:ins>"
            "<w:del><w:r><w:delText>yearly</w:delText></w:r></w:del>"
        )
    )
    last.addprevious(
        _paragraph(
            "<w:r><w:t>Anchor</w:t></w:r><w:r><w:pict><w:txbxContent><w:p><w:r>"
            "<w:t>In a box</w:t></w:r></w:p></w:txbxContent></w:pict></w:r>"
        )
    )
    table = document.add_table(2, 3)
    for index, cell in enumerate(table._cells):
        cell.text = f"c{index}"
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(1, 1).add_table(1, 1).cell(0, 0).text = "nested"
    run = document.add_paragraph("Reviewed").runs[0]
    document.add_comment(run, text="Check the date", author="Sam")

    assert _text(document, "a.docx").split("\n") == [
        "[Header] Contract 42",
        "# Terms",
        "- First",
        "Form field",
        "Paid monthly",
        "Anchor",
        "In a box",
        "| c0 c1 |  | c2 |",
        "| --- | --- | --- |",
        "| c3 | c4 nested | c5 |",
        "Reviewed",
        "[Comment by Sam] Check the date",
    ]


def test_a_damaged_word_part_does_not_lose_the_text(monkeypatch):
    def broken(document):
        raise ValueError("damaged")

    monkeypatch.setattr(file_text, "_comments", broken)
    document = Document()
    document.add_paragraph("Kept")
    assert _text(document, "a.docx") == "Kept"


def test_spreadsheet_values_formulas_and_comments():
    book = Workbook()
    sheet = book.active
    sheet.title = "Sales"
    sheet.append(["Rate", "Name", "Total"])
    sheet.append([0.25, "Lee, Ann\nParis", "=A2*4"])
    sheet["A2"].number_format = "0%"
    sheet["B2"].comment = Comment("Call back", "Sam")
    assert _text(book, "a.xlsx") == (
        '# Sheet: Sales\nRate,Name,Total\n25%,"Lee, Ann Paris",=A2*4\n[Comment on B2] Call back'
    )


def test_slide_groups_and_charts():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(0, 0, 9999, 9999).text_frame.text = "Grouped"
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("Sales", (4, 7))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, 9999, 9999, data)
    points = XyChartData()
    points.add_series("Points").add_data_point(1, 2)
    slide.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, 0, 0, 9999, 9999, points)
    text = _text(deck, "a.pptx")
    assert "Grouped" in text
    assert "| Sales\nQ1 | 4.0\nQ2 | 7.0" in text
    assert "Points: 2.0" in text


def test_word_footnotes():
    document = Document()
    paragraph = document.add_paragraph("Sales grew")
    paragraph._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:footnoteReference w:id="2"/></w:r>'))
    notes = (
        f"<w:footnotes {nsdecls('w')}>"
        '<w:footnote w:type="separator" w:id="0"><w:p/></w:footnote>'
        '<w:footnote w:id="2"><w:p><w:r><w:t>Audited figure</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    )
    kind = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
    part = Part(PackURI("/word/footnotes.xml"), "application/xml", notes.encode(), None)
    document.part.relate_to(part, kind)
    assert _text(document, "a.docx") == "Sales grew[^2]\n[^2]: Audited figure"


def test_slide_diagrams():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    drawing = "http://schemas.openxmlformats.org/drawingml/2006/main"
    diagram = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    data = (
        f'<d:dataModel xmlns:d="{diagram}" xmlns:a="{drawing}"><d:t><a:p><a:r><a:t>Plan</a:t>'
        "</a:r></a:p></d:t><d:t><a:p><a:r><a:t>Build</a:t></a:r></a:p></d:t></d:dataModel>"
    )
    part = SlidePart(
        SlidePackURI("/ppt/diagrams/data1.xml"), "application/xml", None, data.encode()
    )
    link = slide.part.relate_to(part, f"{relations}/diagramData")
    frame = slide.shapes.add_table(1, 1, 0, 0, 9999, 9999)._element
    content = frame.find(f".//{{{drawing}}}graphicData")
    content.clear()
    content.set("uri", diagram)
    content.append(
        parse_xml(f'<d:relIds xmlns:d="{diagram}" xmlns:r="{relations}" r:dm="{link}"/>')
    )
    assert _text(deck, "a.pptx") == "Plan\nBuild"


_BOX = """<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:AlternateContent>
<mc:Choice Requires="wps"><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p></w:txbxContent>
</mc:Choice><mc:Fallback><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p></w:txbxContent>
</mc:Fallback></mc:AlternateContent></w:r>"""


def test_text_boxes_in_cells_and_headers_are_read_once():
    document = Document()
    document.add_table(1, 2).cell(0, 0).paragraphs[0]._p.append(parse_xml(_BOX))
    document.sections[0].header.paragraphs[0]._p.append(parse_xml(_BOX))
    text = _text(document, "a.docx")
    assert "[Header] Boxed\n" in text
    assert "| Boxed |  |" in text


def test_word_equations_and_endnotes():
    document = Document()
    paragraph = document.add_paragraph("Energy ")
    paragraph._p.append(
        parse_xml(
            '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            "<m:r><m:t>E=mc</m:t></m:r></m:oMath>"
        )
    )
    paragraph._p.append(
        parse_xml(f'<w:r {nsdecls("w")}><w:endnoteReference w:id="2"/></w:r>')
    )
    notes = (
        f'<w:endnotes {nsdecls("w")}><w:endnote w:id="2"><w:p><w:r><w:t>Source</w:t></w:r></w:p>'
        "</w:endnote></w:endnotes>"
    )
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"
    part = Part(PackURI("/word/endnotes.xml"), kind, notes.encode(), document.part.package)
    document.part.relate_to(
        part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes"
    )
    text = _text(document, "a.docx")
    assert "Energy E=mc[^e2]" in text
    assert "[^e2]: Source" in text


def test_a_cell_far_away_does_not_fill_the_sheet_with_empty_rows():
    book = Workbook()
    sheet = book.active
    sheet["B2"] = "near"
    sheet["A4"] = "next"
    sheet["C100000"] = "far"
    text = _text(book, "a.xlsx")
    assert text.startswith("# Sheet: Sheet\n\n,near\n\nnext\n")
    assert text.endswith("\n,,far")
    assert text.count("\n") < 200


def test_spreadsheet_currencies_and_codes():
    book = Workbook()
    sheet = book.active
    sheet.append([1250.5, 3, 7, 123, 9])
    formats = ['"$"#,##0.00', "#,##0.00\\ [$€-40C]", "[$MAD] #,##0", "00000", "[$-409]0.00"]
    for cell, number_format in zip(sheet[1], formats):
        cell.number_format = number_format
    assert "1250.5 $,3 €,7 MAD,00123,9" in _text(book, "a.xlsx")


def test_one_damaged_letter_does_not_garble_the_others():
    text = decode_text("Élodie a payé à Orléans, été".encode() + b"\xff fin")
    assert text == "Élodie a payé à Orléans, été\ufffd fin"


def test_a_slide_title_comes_first():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.add_textbox(0, 0, 9999, 9999).text_frame.text = "Body"
    slide.shapes.title.text = "Title"
    slide.shapes._spTree.append(slide.shapes.title._element)
    assert _text(deck, "a.pptx") == "Title\nBody"


def test_links_in_sheets_and_slides_keep_their_address():
    book = Workbook()
    book.active["A1"] = "Offer"
    book.active["A1"].hyperlink = "https://example.com/offer"
    assert "Offer (https://example.com/offer)" in _text(book, "a.xlsx")

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    paragraph = slide.shapes.add_textbox(0, 0, 9999, 9999).text_frame.paragraphs[0]
    for word in ("Our ", "offer"):
        run = paragraph.add_run()
        run.text = word
        run.hyperlink.address = "https://example.com/offer"
    assert _text(deck, "a.pptx") == "Our offer (https://example.com/offer)"


def _numbered(levels, num_extra="", second=""):
    """A Word document with a list definition of its own, as list 77 (and 78)."""
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    document = Document()
    root = document.part.numbering_part.element
    xml = "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="{start}"/><w:numFmt w:val="{style}"/>'
        f'<w:lvlText w:val="{text}"/></w:lvl>'
        for n, (start, style, text) in enumerate(levels)
    )
    definition = parse_xml(
        f'<w:abstractNum {nsdecls("w")} w:abstractNumId="77">{xml}</w:abstractNum>'
    )
    root.insert(0, definition)
    for number, extra in ((77, num_extra), (78, second)):
        root.append(
            parse_xml(
                f'<w:num {nsdecls("w")} w:numId="{number}"><w:abstractNumId w:val="77"/>{extra}</w:num>'
            )
        )

    def add(text, level=0, number=77, target=document, style=None):
        paragraph = target.add_paragraph(text, style=style)
        paragraph._p.get_or_add_pPr().append(
            parse_xml(
                f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'
            )
        )
        return paragraph

    return document, add


def test_word_list_numbers_are_kept():
    from app.services.documents.file_text import word_text

    restart = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    document, add = _numbered(
        [(1, "decimal", "%1."), (1, "decimal", "%1.%2"), (1, "lowerLetter", "(%3)")],
        second=restart,
    )
    add("Purpose")
    add("Scope")
    add("Staff", 1)
    add("Visitors", 1)
    add("Children", 2)
    document.add_paragraph("A paragraph between two items.")
    add("Payment")
    add("Late payment", 1)
    add("Another list", number=78)
    add("Its second item", number=78)
    assert word_text(document).split("\n") == [
        "1. Purpose",
        "2. Scope",
        "  2.1 Staff",
        "  2.2 Visitors",
        "    (a) Children",
        "A paragraph between two items.",
        "3. Payment",
        "  3.1 Late payment",
        "1. Another list",
        "2. Its second item",
    ]


def test_word_numbers_of_headings_styles_and_cells():
    from app.services.documents.file_text import word_text

    document, add = _numbered([(4, "upperRoman", "Article %1"), (1, "decimal", "%1.%2")])
    add("Rent", style="Heading 1")
    add("Deposit", style="Heading 1")
    document.add_paragraph("First step", style="List Number")
    document.add_paragraph("Second step", style="List Number")
    document.add_paragraph("A bullet", style="List Bullet")
    table = document.add_table(rows=1, cols=2)
    add("", number=77, target=table.cell(0, 0))
    table.cell(0, 1).text = "Repairs"
    text = word_text(document)
    assert "# Article IV Rent\n# Article V Deposit\n" in text
    assert "1. First step\n2. Second step\n- A bullet\n" in text
    assert "| Article VI | Repairs |" in text


def test_word_symbols_are_read():
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    from app.services.documents.file_text import word_text

    document = Document()
    for font, code, text in (
        ("Wingdings", "F0FE", " Agreed"),
        ("Wingdings", "F0A8", " Refused"),
        ("Symbol", "F0B1", " 5"),
        ("Wingdings", "F04A", "Smile"),
    ):
        paragraph = document.add_paragraph()
        paragraph.add_run()._r.append(
            parse_xml(f'<w:sym {nsdecls("w")} w:font="{font}" w:char="{code}"/>')
        )
        paragraph.add_run(text)
    assert word_text(document).split("\n") == ["☑ Agreed", "☐ Refused", "± 5", "Smile"]

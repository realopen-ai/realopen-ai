"""Reports use the language and the direction of their text."""

from datetime import date

import pytest
from docx import Document
from docx.oxml.ns import qn

from app.services.artifacts import report_gen
from app.services.artifacts.report_language import report_language

FRENCH = (
    "# L'énergie solaire au Maroc\n*Pour les petites entreprises*\n\n## Résumé exécutif\n"
    "Le Maroc profite de **3000 heures** de soleil par an.\n\n## Le marché\nLes prix baissent."
)
ARABIC = (
    "# الطاقة الشمسية في المغرب\n*فرص الاستثمار*\n\n## الملخص التنفيذي\n"
    "يستفيد المغرب من **3000 ساعة** من الشمس.\n\n## الأسعار\n- تنخفض الأسعار كل سنة\n\n"
    "| النظام | السعر |\n|---|---|\n| متصل بالشبكة | 45000 |\n\n> استثمار طويل الأمد\n\n"
    "```python\npower = 3\n```"
)
ENGLISH = "# Solar energy in Morocco\n\n## Executive Summary\nPrices are falling in the market."


@pytest.mark.parametrize(
    "markdown,code,day,expected",
    [
        (ENGLISH, "en", date(2026, 3, 4), "04 March 2026"),
        (FRENCH, "fr", date(2026, 3, 4), "4 mars 2026"),
        (FRENCH, "fr", date(2026, 8, 1), "1er août 2026"),
        (ARABIC, "ar", date(2026, 3, 4), "4 مارس 2026"),
    ],
)
def test_language_and_date(markdown, code, day, expected):
    language = report_language(markdown)
    assert language.code == code
    assert language.date(day) == expected


@pytest.mark.parametrize("markdown", [ENGLISH, FRENCH, ARABIC])
def test_the_summary_is_highlighted_in_every_language(markdown):
    html = report_gen._wrap_summary(report_gen._markdown_to_html(markdown))
    assert html.count('class="summary"') == 1


@pytest.mark.parametrize("title", ["Sources", "Références", "References", "Bibliographie", "المراجع"])
def test_figures_of_the_source_list_are_not_checked(title):
    passages = report_gen._report_passages(f"# T\n\n## Text\nOne 12\n\n## {title}\nBook, 1987")
    assert not any("1987" in text for _, text in passages)


@pytest.mark.parametrize(
    "markdown,expected",
    [
        (ENGLISH, ["R E P O R T", "Table of Contents", "Page  of "]),
        (FRENCH, ["R A P P O R T", "Table des matières", "Page  sur "]),
        (ARABIC, ["تقرير", "المحتويات", "صفحة  من "]),
    ],
)
def test_word_report(tmp_path, markdown, expected):
    path = tmp_path / "report.docx"
    report_gen._generate_docx(markdown, path)
    doc = Document(path)
    texts = [paragraph.text for paragraph in doc.paragraphs]
    assert texts[0] == expected[0] and expected[1] in texts
    assert doc.sections[0].footer.paragraphs[0].text == expected[2]
    # Borders belong in the settings of a paragraph or style, before the spacing.
    for root in (doc.element, doc.styles.element):
        for border in root.iter(qn("w:pBdr")):
            assert border.getparent().tag == qn("w:pPr")
    names = [item.tag for item in doc.styles["Heading 2"].element.pPr]
    assert names.index(qn("w:pBdr")) < names.index(qn("w:spacing"))
    direction = doc.styles["Normal"].element.pPr.find(qn("w:bidi"))
    assert (direction is not None) == (markdown is ARABIC)


def test_arabic_word_report_reads_from_the_right(tmp_path):
    path = tmp_path / "report.docx"
    report_gen._generate_docx(ARABIC, path)
    doc = Document(path)
    assert doc.tables[0]._tbl.tblPr.find(qn("w:bidiVisual")) is not None
    cells = [cell.paragraphs[0].runs[0] for cell in doc.tables[0].rows[1].cells]
    assert [run.font.rtl for run in cells] == [True, None]
    # Numbers are as large as the text next to them.
    sizes = {run._r.rPr.find(qn("w:szCs")).get(qn("w:val")) for run in cells}
    assert sizes == {"20"}
    bold = next(run for p in doc.paragraphs for run in p.runs if run.text == "3000 ساعة")
    assert bold.font.cs_bold is True
    code = next(paragraph for paragraph in doc.paragraphs if paragraph.text == "power = 3")
    assert code._p.pPr.find(qn("w:bidi")).get(qn("w:val")) == "0"
    quote = next(paragraph for paragraph in doc.paragraphs if "طويل" in paragraph.text)
    assert [edge.tag for edge in quote._p.pPr.find(qn("w:pBdr"))] == [qn("w:right")]


@pytest.mark.parametrize(
    "markdown,expected,direction",
    [(FRENCH, ["Rapport", "Table des matières", '"Page " counter'], False)]
    + [(ARABIC, ["تقرير", "المحتويات", '"صفحة " counter'], True)],
)
def test_pdf_report(tmp_path, monkeypatch, markdown, expected, direction):
    weasyprint = pytest.importorskip("weasyprint", exc_type=(ImportError, OSError))
    seen = {}

    class Page:
        def __init__(self, string):
            seen["html"] = string

        def write_pdf(self, path, stylesheets):
            seen["css"] = stylesheets[0]

    monkeypatch.setattr(weasyprint, "HTML", Page)
    monkeypatch.setattr(weasyprint, "CSS", lambda string: string)
    report_gen._generate_pdf(markdown, tmp_path / "report.pdf")
    assert expected[0] in seen["html"] and expected[1] in seen["html"]
    assert expected[2] in seen["css"] and "__" not in seen["css"]
    assert ("direction: rtl" in seen["css"]) is direction

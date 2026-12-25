"""Fixed texts, dates and direction of reports, in the language they are written in."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Tuple

from app.services.artifacts.excel_translate import is_arabic, request_language


@dataclass(frozen=True)
class ReportLanguage:
    code: str
    report: str
    contents: str
    page: str
    of: str
    months: Tuple[str, ...]
    right_to_left: bool = False

    def date(self, day: date) -> str:
        number = "1er" if self.code == "fr" and day.day == 1 else str(day.day)
        if self.code == "en":
            number = f"{day.day:02d}"
        return f"{number} {self.months[day.month - 1]} {day.year}"


ENGLISH = ReportLanguage(
    "en",
    "Report",
    "Table of Contents",
    "Page",
    "of",
    (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
)
_LANGUAGES = {
    "en": ENGLISH,
    "fr": ReportLanguage(
        "fr",
        "Rapport",
        "Table des matières",
        "Page",
        "sur",
        (
            "janvier",
            "février",
            "mars",
            "avril",
            "mai",
            "juin",
            "juillet",
            "août",
            "septembre",
            "octobre",
            "novembre",
            "décembre",
        ),
    ),
    "ar": ReportLanguage(
        "ar",
        "تقرير",
        "المحتويات",
        "صفحة",
        "من",
        (
            "يناير",
            "فبراير",
            "مارس",
            "أبريل",
            "مايو",
            "يونيو",
            "يوليو",
            "أغسطس",
            "سبتمبر",
            "أكتوبر",
            "نوفمبر",
            "ديسمبر",
        ),
        right_to_left=True,
    ),
}


def report_language(markdown: str) -> ReportLanguage:
    """The language most of a report is written in; English when unsure."""
    return _LANGUAGES[request_language(markdown)]


# What follows the direction in a paragraph's settings. Word expects this order.
AFTER_BIDI = tuple(
    f"w:{name}"
    for name in (
        "adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap "
        "jc textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr "
        "pPrChange"
    ).split()
)

# Added after the main styles, so the page is read from the right.
RIGHT_TO_LEFT_CSS = """
@page {
    @top-left { content: "__DOC_DATE__"; direction: rtl; }
    @top-right { content: "__DOC_TITLE__"; direction: rtl; }
    @bottom-center { direction: rtl; }
}
body { direction: rtl; text-align: right; }
.cover-eyebrow { letter-spacing: 0; }
.cover-ring { right: auto; left: -28mm; }
.cover-ring2 { left: -12mm; }
.cover-glow { left: auto; right: -34mm; }
.toc-list li.lvl3 > a { padding-left: 0; padding-right: 7mm; }
.content h2::before { margin-right: 0; margin-left: 7pt; }
.content h3::before { margin-right: 0; margin-left: 5pt; }
.content p { text-align: right; }
.summary, blockquote { border-left: none; border-right: 2.5pt solid #C9A227; }
ul, ol { padding-left: 0; padding-right: 18pt; }
.toc-list { padding-right: 0; }
thead th { text-align: right; }
pre, code { direction: ltr; text-align: left; }
.formula { display: inline-block; direction: ltr; }
"""


def set_docx_right_to_left(doc) -> None:
    """Turn a finished Word document into one read from the right."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def set_bidi(properties, value: str = "1") -> None:
        bidi = OxmlElement("w:bidi")
        bidi.set(qn("w:val"), value)
        properties.insert_element_before(bidi, *AFTER_BIDI)

    # Every other style is based on this one.
    set_bidi(doc.styles["Normal"].element.get_or_add_pPr())
    for table in doc.tables:
        visual = OxmlElement("w:bidiVisual")
        style = table._tbl.tblPr.find(qn("w:tblStyle"))
        table._tbl.tblPr.insert(0 if style is None else 1, visual)

    paragraphs = [*doc.paragraphs, *doc.sections[0].footer.paragraphs]
    paragraphs += [
        paragraph for table in doc.tables for cell in table._cells for paragraph in cell.paragraphs
    ]
    for paragraph in paragraphs:
        runs = paragraph.runs + [run for link in paragraph.hyperlinks for run in link.runs]
        if (
            runs
            and all(run.font.name == "Consolas" for run in runs)
            and paragraph.style.name == "Normal"
        ):
            set_bidi(paragraph._p.get_or_add_pPr(), "0")  # code
            place = paragraph.paragraph_format
            if place.left_indent:  # Its list item starts on the right.
                place.right_indent, place.left_indent = place.left_indent, None
            continue
        for border in paragraph._p.iter(qn("w:pBdr")):
            for left in border.findall(qn("w:left")):
                left.tag = qn("w:right")
        for run in runs:
            # Arabic text, and numbers next to it, have their own size and weight.
            font = run.font
            if is_arabic(run.text):
                font.rtl = True
            heading = paragraph.style if paragraph.style.name.startswith("Heading") else None
            font.cs_bold = font.bold or bool(heading and heading.font.bold) or None
            font.cs_italic = font.italic
            size = font.size or (heading or doc.styles["Normal"]).font.size
            complex_size = OxmlElement("w:szCs")
            complex_size.set(qn("w:val"), str(int(size.pt * 2)))
            properties = run._r.get_or_add_rPr()
            for old in properties.findall(qn("w:szCs")):
                properties.remove(old)
            properties.insert_element_before(
                complex_size,
                "w:highlight",
                "w:u",
                "w:effect",
                "w:bdr",
                "w:shd",
                "w:fitText",
                "w:vertAlign",
                "w:rtl",
                "w:cs",
                "w:em",
                "w:lang",
            )

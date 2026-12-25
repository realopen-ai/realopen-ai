"""Generated Office files carry their own title, not details of the library."""

from datetime import datetime, timedelta, timezone

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from app.services.artifacts import excel_gen, pptx_gen, report_gen


def _excel(path, filename="Budget_familial.xlsx"):
    table = {"start_cell": "A1", "headers": ["Item", "Cost"], "rows": [["Rent", 900]]}
    spec = {"filename": filename, "sheets": [{"name": "Dépenses", "tables": [table]}]}
    excel_gen._build_xlsx(excel_gen._normalize_spec(spec), path)
    return load_workbook(path).properties


def _word(path):
    report_gen._generate_docx("# خطة العمل\n\nText.", path)
    return Document(str(path)).core_properties


def _slides(path):
    slides = pptx_gen._parse_slides("# Plan\x0b 2027\n---\n## Goals\n- One\n- Two")
    theme = pptx_gen.BUILTIN_THEMES[pptx_gen.DEFAULT_TEMPLATE]
    pptx_gen._render_deck(slides, theme, "Topic", path)
    return Presentation(str(path)).core_properties


@pytest.mark.parametrize(
    "build,suffix,title",
    [
        (_excel, "xlsx", "Budget familial"),
        (_word, "docx", "خطة العمل"),
        (_slides, "pptx", "Plan 2027"),
    ],
)
def test_the_file_says_what_it_is(tmp_path, build, suffix, title):
    details = build(tmp_path / f"file.{suffix}")
    assert " ".join(details.title.split()) == title
    now = datetime.now(timezone.utc)
    for date in (details.created, details.modified):
        assert abs(now - date.replace(tzinfo=timezone.utc)) < timedelta(minutes=5)
    for field in ("creator", "lastModifiedBy", "author", "last_modified_by", "comments"):
        assert not getattr(details, field, None)


def test_an_unnamed_workbook_takes_the_name_of_its_first_sheet(tmp_path):
    assert _excel(tmp_path / "file.xlsx", None).title == "Dépenses"

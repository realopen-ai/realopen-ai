"""Tests for the PPTX generation service (app/services/artifacts/pptx_gen.py) — the
theme-engine rewrite. The existing test_pptx_*_viewer.py files cover the
slide/notes VIEWERS; this file covers the GENERATOR itself.

Scope:
1. Text sanitization — _sanitize_text / _first_sentence (XML-hostile LLM
   output handling).
2. Colour helpers — _hex/_to_int/_luminance/_blend/_is_dark.
3. Themes — builtin catalog, ThemeSpec derived colours, _resolve_theme
   (builtin / unknown / on-disk custom template) and _theme_from_template
   (real .pptx theme extraction + corrupt-file fallback).
4. Slide parsing — _parse_slides (titles, sections, bullets, numbered
   lists, notes, notes-derived bullets) and _is_closing_slide.
5. Layout/metrics helpers — _bullet_metrics, _count_words,
   _count_paragraphs, _blank_layout, _draw_footer, _set_notes, _add_text.
6. Post-processing XML units — _fix_app_xml, _strip_printer_settings_rels,
   _strip_bin_content_type (pure lxml over hand-built XML).
7. Rendering e2e — _render_deck/_build_pptx produce REAL .pptx files in
   tmp dirs for every builtin theme (16:9, notes, printerSettings
   stripped, app.xml resynced); post-process failure is non-fatal.
8. LLM flow — _generate_slide_markdown with mocked model resolution +
   providers.chat_once (fence stripping, empty content, missing model).
9. Public API — generate_presentation with the LLM step mocked: result
   contract, slide capping, filename sanitization, error branches,
   optional LibreOffice thumbnail (mocked).
10. DB template helpers — _get_available_templates_from_db /
    _get_templates_with_descriptions against a fake session factory.
11. _get_reports_dir uses central storage and rejects an invalid explicit root,
    plus the bug-fixed _strip_printer_settings_rels behaviour.

Mocks:
- NO Ollama/LLM: providers.chat_once and _generate_slide_markdown are
  patched (never a real network call).
- NO database: app.db.session.async_session_factory is replaced with a
  fake context manager.
- LibreOffice availability/thumbnail calls are patched.
- Real files are generated with python-pptx into tmp_path only.
"""

import sys
import uuid
import json
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.artifacts import pptx_gen as pg  # noqa: E402
from app.services.artifacts import pptx_render as render  # noqa: E402
from app.services.artifacts import pptx_slides as slides_format  # noqa: E402

SAMPLE_MD = """# Deck Title
> Opening notes here.

---

## Section One
> Section notes.

- Bullet **one**
- Bullet two
* Star bullet

---

Content Slide Title
1. Numbered first
2. Numbered second
Plain text becomes a bullet

---

# Thank You
> Bye for now.
"""

# ── Fake DB layer ───────────────────────────────────────────────────


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class FakeDB:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, *_args, **_kwargs):
        return FakeResult(self._rows)


class FakeSessionCtx:
    def __init__(self, db):
        self._db = db

    async def __aenter__(self):
        return self._db

    async def __aexit__(self, *exc):
        return False


def _db_patch(rows=None, error=None):
    if error:

        def factory():
            raise error

    else:
        factory = lambda: FakeSessionCtx(FakeDB(rows))  # noqa: E731
    return patch("app.db.session.async_session_factory", factory)


@pytest.fixture
def reports_dir(tmp_path, monkeypatch):
    """Isolate report output into the test's tmp dir."""
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(pg, "_get_reports_dir", lambda: reports)
    return reports


@pytest.fixture
def no_libreoffice():
    with patch("app.services.documents.libreoffice.is_available", return_value=False):
        yield


# ══════════════════════════════════════════════════════════════════════
# 1. Sanitization
# ══════════════════════════════════════════════════════════════════════


class TestSanitizeText:
    def test_empty_and_none(self):
        assert pg._sanitize_text("") == ""
        assert pg._sanitize_text(None) == ""

    def test_normal_text_untouched(self):
        assert pg._sanitize_text("Hello, world!") == "Hello, world!"

    def test_newlines_normalized(self):
        assert pg._sanitize_text("a\r\nb\rc") == "a\nb\nc"

    def test_tabs_replaced_by_space(self):
        assert pg._sanitize_text("a\tb") == "a b"

    def test_weird_whitespace_replaced(self):
        # Zero-width joiner + BOM + line separator → single spaces.
        assert pg._sanitize_text("a\u200bb\ufeffc\u2028d") == "a b c d"

    def test_control_chars_stripped(self):
        # Vertical tab, form feed, DEL, C1 control are removed entirely.
        assert pg._sanitize_text("a\x0bb\x0cc\x7fd\x9fe") == "abcde"

    def test_long_space_runs_collapsed(self):
        assert pg._sanitize_text("a      b") == "a  b"

    def test_result_stripped(self):
        assert pg._sanitize_text("  padded  ") == "padded"


# ══════════════════════════════════════════════════════════════════════
# 2. Colour helpers
# ══════════════════════════════════════════════════════════════════════


class TestColorHelpers:
    def test_hex_parses_with_and_without_hash(self):
        assert pg._hex("#0F2740") == pg._hex("0F2740")

    def test_to_int_roundtrip(self):
        color = pg._hex("3E7CB1")
        assert render._to_int(color) == 0x3E7CB1

    def test_luminance_extremes(self):
        assert pg._luminance(pg._hex("FFFFFF")) == 1.0
        assert pg._luminance(pg._hex("000000")) == 0.0
        assert 0.0 < pg._luminance(pg._hex("808080")) < 1.0

    def test_blend_endpoints(self):
        c1, c2 = pg._hex("FF0000"), pg._hex("0000FF")
        assert pg._blend(c1, c2, 0.0) == c2
        assert pg._blend(c1, c2, 1.0) == c1

    def test_blend_clamps_ratio(self):
        c1, c2 = pg._hex("FF0000"), pg._hex("0000FF")
        assert pg._blend(c1, c2, 5.0) == c1
        assert pg._blend(c1, c2, -3.0) == c2

    def test_blend_midpoint(self):
        assert pg._blend(pg._hex("000000"), pg._hex("FFFFFF"), 0.5) == pg._hex("808080")

    def test_is_dark(self):
        assert pg._is_dark(pg._hex("0F2740")) is True
        assert pg._is_dark(pg._hex("FFFFFF")) is False


# ══════════════════════════════════════════════════════════════════════
# 3. Themes
# ══════════════════════════════════════════════════════════════════════


class TestThemes:
    def test_builtin_themes_match_template_list(self):
        assert set(pg.BUILTIN_THEMES) == set(pg.AVAILABLE_TEMPLATES)
        assert pg.DEFAULT_TEMPLATE == "corporate"
        assert pg.MAX_SLIDES == 25

    def test_builtin_theme_flags(self):
        for theme in pg.BUILTIN_THEMES.values():
            assert theme.dark is pg._is_dark(theme.bg)
            assert theme.inverted().dark is pg._is_dark(theme.cover)

    def test_builtin_catalog_has_descriptions(self):
        catalog = pg._builtin_theme_catalog()
        assert ("corporate", "Corporate — Clean white slides with a navy cover and blue accents") in catalog
        assert len(catalog) == len(pg.AVAILABLE_TEMPLATES)

    def test_resolve_theme_builtin(self):
        slug, theme = pg._resolve_theme("corporate")
        assert slug == "corporate"
        assert theme is pg.BUILTIN_THEMES["corporate"]

    def test_resolve_theme_normalizes_case_and_spaces(self):
        slug, theme = pg._resolve_theme("  MODERN  ")
        assert slug == "modern"
        assert theme is pg.BUILTIN_THEMES["modern"]

    def test_resolve_theme_none_uses_default(self):
        slug, theme = pg._resolve_theme(None)
        assert slug == pg.DEFAULT_TEMPLATE
        assert theme is pg.BUILTIN_THEMES[pg.DEFAULT_TEMPLATE]

    def test_resolve_theme_unknown_falls_back(self):
        slug, theme = pg._resolve_theme("does-not-exist")
        assert slug == pg.DEFAULT_TEMPLATE
        assert theme is pg.BUILTIN_THEMES[pg.DEFAULT_TEMPLATE]

    def test_resolve_theme_custom_file_on_disk(self, tmp_path, monkeypatch):
        from pptx import Presentation

        template = tmp_path / "brandkit.pptx"
        Presentation().save(str(template))
        monkeypatch.setattr(pg, "_get_templates_dir", lambda: tmp_path)

        slug, theme = pg._resolve_theme("brandkit")
        assert slug == "brandkit"
        assert theme.name == "brandkit"
        assert theme.display_name == "Brandkit"
        assert theme.title_font == "Calibri"
        assert theme.body_font == "Calibri"
        assert theme.dark is False

    def test_resolve_theme_custom_in_custom_subdir(self, tmp_path, monkeypatch):
        from pptx import Presentation

        custom_dir = tmp_path / "custom"
        custom_dir.mkdir()
        Presentation().save(str(custom_dir / "shiny.pptx"))
        monkeypatch.setattr(pg, "_get_templates_dir", lambda: tmp_path)
        monkeypatch.setattr(pg.settings, "REALOPEN_DATA_DIR", str(tmp_path / "data"))

        slug, theme = pg._resolve_theme("shiny")
        assert slug == "shiny"
        assert theme.name == "shiny"

    def test_theme_from_template_corrupt_file_falls_back(self, tmp_path):
        broken = tmp_path / "broken.pptx"
        broken.write_bytes(b"this is not a zip file")
        theme = pg._theme_from_template(broken)
        assert theme is pg.BUILTIN_THEMES[pg.DEFAULT_TEMPLATE]

    def test_theme_from_dark_template_with_frame(self, tmp_path):
        """Explicit dark master background + full-width outline on the title
        layout → dark theme with the 'frame' decorative style."""
        from lxml import etree
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.oxml.ns import qn

        prs = Presentation()
        master = prs.slide_masters[0]
        master.background.fill.solid()
        master.background.fill.fore_color.rgb = RGBColor(0x11, 0x11, 0x33)

        # A full-width, no-fill outlined rect on layout 0 → "frame" decor.
        sp_tree = prs.slide_layouts[0].shapes._spTree
        sp = etree.SubElement(sp_tree, qn("p:sp"))
        nv = etree.SubElement(sp, qn("p:nvSpPr"))
        cnv = etree.SubElement(nv, qn("p:cNvPr"))
        cnv.set("id", "99")
        cnv.set("name", "FrameOutline")
        etree.SubElement(nv, qn("p:cNvSpPr"))
        sp_pr = etree.SubElement(sp, qn("p:spPr"))
        xfrm = etree.SubElement(sp_pr, qn("a:xfrm"))
        off = etree.SubElement(xfrm, qn("a:off"))
        off.set("x", "0")
        off.set("y", "0")
        ext = etree.SubElement(xfrm, qn("a:ext"))
        ext.set("cx", str(int(prs.slide_width)))
        ext.set("cy", "457200")
        prst = etree.SubElement(sp_pr, qn("a:prstGeom"))
        prst.set("prst", "rect")
        etree.SubElement(prst, qn("a:avLst"))
        etree.SubElement(sp_pr, qn("a:noFill"))
        ln = etree.SubElement(sp_pr, qn("a:ln"))
        fill = etree.SubElement(ln, qn("a:solidFill"))
        clr = etree.SubElement(fill, qn("a:srgbClr"))
        clr.set("val", "D4AF37")

        template = tmp_path / "darkframe.pptx"
        prs.save(str(template))

        theme = pg._theme_from_template(template)
        assert theme.dark is True
        assert theme.decor == "frame"
        assert theme.bg == pg._hex("111133")
        assert theme.title == pg._hex("FFFFFF")
        assert theme.display_name == "Darkframe"

    def test_theme_extraction_without_theme_rel_falls_back(self):
        """A master without a theme relationship → builtin default theme."""
        from unittest.mock import MagicMock

        fake_master = MagicMock()
        fake_master.part.rels = {}  # no theme relationship
        fake_prs = MagicMock()
        fake_prs.slide_masters = [fake_master]
        with patch("pptx.Presentation", return_value=fake_prs):
            theme = pg._theme_from_template(Path("never-opened.pptx"))
        assert theme is pg.BUILTIN_THEMES[pg.DEFAULT_TEMPLATE]

    def test_theme_extraction_tolerates_missing_colors(self, tmp_path):
        """A theme missing dk2 / carrying an invalid lt2 falls back gracefully."""
        import re
        import zipfile

        from pptx import Presentation

        template = tmp_path / "partial.pptx"
        Presentation().save(str(template))

        with zipfile.ZipFile(template) as src:
            entries = {name: src.read(name) for name in src.namelist()}
        theme = entries["ppt/theme/theme1.xml"].decode("utf-8")
        # dk2 removed entirely; lt2 carries an unparsable colour value.
        theme = re.sub(r"<a:dk2>.*?</a:dk2>", "", theme, flags=re.DOTALL)
        theme = re.sub(
            r'(<a:lt2>)<a:srgbClr val="[0-9A-Fa-f]{6}"/>(</a:lt2>)',
            r"\1<a:srgbClr val='XYZ'/>\2",
            theme,
        )
        entries["ppt/theme/theme1.xml"] = theme.encode("utf-8")
        with zipfile.ZipFile(template, "w") as out:
            for name, data in entries.items():
                out.writestr(name, data)

        spec = pg._theme_from_template(template)
        # dk2 → dk1 fallback, lt2 → lt1 fallback; extraction still succeeds
        # (a light deck on the lt1 background with default decor).
        assert spec.bg == pg._hex("FFFFFF")
        assert spec.dark is False
        assert spec.decor == "circles"
        assert spec.accent == pg._hex("4F81BD")
        assert spec.accent2 == pg._hex("C0504D")

    def test_theme_extraction_skips_malformed_decor_shapes(self, tmp_path):
        """Non-frame decorative shapes are skipped; broken geometry is tolerated."""
        from lxml import etree
        from pptx import Presentation
        from pptx.oxml.ns import qn

        prs = Presentation()
        sp_tree = prs.slide_layouts[0].shapes._spTree
        next_id = [90]

        def _new_sp():
            sp = etree.SubElement(sp_tree, qn("p:sp"))
            nv = etree.SubElement(sp, qn("p:nvSpPr"))
            cnv = etree.SubElement(nv, qn("p:cNvPr"))
            cnv.set("id", str(next_id[0]))
            cnv.set("name", f"Decor {next_id[0]}")
            next_id[0] += 1
            etree.SubElement(nv, qn("p:cNvSpPr"))
            return sp

        # 1. Shape with no spPr at all → skipped.
        _new_sp()

        # 2. spPr without prstGeom → skipped.
        sp = _new_sp()
        sp_pr = etree.SubElement(sp, qn("p:spPr"))
        etree.SubElement(sp_pr, qn("a:noFill"))

        # 3. Rect with a solid fill (no noFill) → not an outline → skipped.
        sp = _new_sp()
        sp_pr = etree.SubElement(sp, qn("p:spPr"))
        prst = etree.SubElement(sp_pr, qn("a:prstGeom"))
        prst.set("prst", "rect")
        fill = etree.SubElement(sp_pr, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:srgbClr")).set("val", "000000")

        # 4. Rect with noFill but no outline → skipped.
        sp = _new_sp()
        sp_pr = etree.SubElement(sp, qn("p:spPr"))
        etree.SubElement(sp_pr, qn("a:prstGeom")).set("prst", "rect")
        etree.SubElement(sp_pr, qn("a:noFill"))

        # 5. Full outline rect whose extent is unparsable → tolerated.
        sp = _new_sp()
        sp_pr = etree.SubElement(sp, qn("p:spPr"))
        etree.SubElement(sp_pr, qn("a:prstGeom")).set("prst", "rect")
        etree.SubElement(sp_pr, qn("a:noFill"))
        etree.SubElement(sp_pr, qn("a:ln"))
        xfrm = etree.SubElement(sp_pr, qn("a:xfrm"))
        ext = etree.SubElement(xfrm, qn("a:ext"))
        ext.set("cx", "not-a-number")
        ext.set("cy", "100")

        template = tmp_path / "decor.pptx"
        prs.save(str(template))

        spec = pg._theme_from_template(template)
        # No valid frame found → light default decor, extraction succeeds.
        assert spec.decor in ("bars", "circles")
        assert spec.dark is False


# ══════════════════════════════════════════════════════════════════════
# 4. Slide parsing
# ══════════════════════════════════════════════════════════════════════


class TestParseSlides:
    def test_parses_full_markdown(self):
        slides = pg._parse_slides(SAMPLE_MD)
        assert len(slides) == 4

        title_slide = slides[0]
        assert title_slide.title == "Deck Title"
        assert title_slide.is_section is False
        assert title_slide.notes == "Opening notes here."
        # Title and closing slides keep their notes out of the bullets, so
        # they are drawn with their own design.
        assert title_slide.bullets == []

        section = slides[1]
        assert section.is_section is True
        assert section.title == "Section One"
        assert section.notes == "Section notes."
        assert section.bullets == ["Bullet one", "Bullet two", "Star bullet"]

        content = slides[2]
        assert content.title == "Content Slide Title"
        assert content.bullets == [
            "Numbered first",
            "Numbered second",
            "Plain text becomes a bullet",
        ]

        closing = slides[3]
        assert closing.title == "Thank You"
        assert closing.bullets == []
        assert closing.notes.startswith("Bye for now.")

    def test_content_slide_with_only_notes_gets_a_bullet(self):
        slides = pg._parse_slides("# T\n---\n# Topic\n> One fact. More.\n---\n# End")
        assert slides[1].bullets == ["One fact."]

    def test_empty_input(self):
        assert pg._parse_slides("") == []
        assert pg._parse_slides("   \n  \n") == []

    def test_separators_only(self):
        assert pg._parse_slides("---\n---\n---") == []

    def test_separator_with_surrounding_whitespace(self):
        slides = pg._parse_slides("# A\n --- \n# B")
        assert [s.title for s in slides] == ["A", "B"]

    def test_bold_and_emphasis_stripped_from_bullets(self):
        slides = pg._parse_slides("# T\n- **bold** and *italic*")
        assert slides[0].bullets == ["bold and italic"]

    def test_bare_quote_note_line(self):
        slides = pg._parse_slides("# T\n>note without space")
        assert slides[0].notes == "note without space"

    def test_multiline_notes_joined(self):
        slides = pg._parse_slides("# T\n> line one\n> line two")
        assert slides[0].notes == "line one\nline two"

    def test_h2_marks_section(self):
        slides = pg._parse_slides("## Just a section")
        assert slides[0].is_section is True
        assert slides[0].title == "Just a section"

    def test_plain_text_before_title_becomes_title(self):
        slides = pg._parse_slides("First line is title\nSecond becomes bullet")
        assert slides[0].title == "First line is title"
        assert slides[0].bullets == ["Second becomes bullet"]

    def test_empty_segments_dropped(self):
        slides = pg._parse_slides("# Real\n\n---\n\n   \n")
        assert len(slides) == 1
        assert slides[0].title == "Real"


class TestIsClosingSlide:
    def _slide(self, title):
        slide = pg.Slide()
        slide.title = title
        return slide

    def test_last_thank_you_slide(self):
        assert slides_format._is_closing_slide(self._slide("Thank You"), 4, 5) is True

    @pytest.mark.parametrize("title", ["Questions?", "Conclusion", "Key Takeaways", "Q&A"])
    def test_other_closing_patterns(self, title):
        assert slides_format._is_closing_slide(self._slide(title), 2, 3) is True

    def test_not_last_slide(self):
        assert slides_format._is_closing_slide(self._slide("Thank You"), 0, 5) is False

    def test_short_deck_never_closing(self):
        assert slides_format._is_closing_slide(self._slide("Thank You"), 1, 2) is False

    def test_regular_last_slide(self):
        assert slides_format._is_closing_slide(self._slide("Budget Details"), 3, 4) is False

    def test_empty_title(self):
        assert slides_format._is_closing_slide(self._slide(""), 2, 3) is False


# ══════════════════════════════════════════════════════════════════════
# 5. Metrics + layout helpers
# ══════════════════════════════════════════════════════════════════════


class TestTextFitting:
    def test_short_text_gets_the_largest_size(self):
        assert render._fit(["a"], 5, 3, (26, 20, 10)) == 26

    def test_more_text_gets_a_smaller_size_that_fits(self):
        texts = ["A sentence of ordinary length for a slide"] * 8
        size = render._fit(texts, 5, 3, (26, 20, 16, 12, 10), gap=0.75)
        assert size < 26
        assert render._text_height(texts, size, 5, gap=0.75) <= 3

    def test_unbreakable_words_and_wide_scripts_wrap(self):
        assert render._line_count("x" * 200, 20, 3) > 3
        assert render._line_count("远" * 40, 20, 3) >= 4


class TestCounts:
    def _slides(self):
        first = pg.Slide()
        first.title = "Two words"
        first.bullets = ["one two three", "four"]
        first.notes = "five six"
        second = pg.Slide()
        second.title = "Solo"
        second.bullets = []
        second.notes = ""
        return [first, second]

    def test_count_words(self):
        # 2 + (3 + 1) + 2 + 1 + 0 = 9
        assert pg._count_words(self._slides()) == 9

    def test_count_paragraphs(self):
        # titles (2) + bullets (2)
        assert pg._count_paragraphs(self._slides()) == 4


class TestLayoutHelpers:
    def test_blank_layout_found(self):
        from pptx import Presentation

        layout = render._blank_layout(Presentation())
        assert layout.name.lower() == "blank"

    def test_blank_layout_falls_back_to_placeholder_free_layout(self):
        from pptx import Presentation

        prs = Presentation()
        for layout in prs.slide_layouts:
            layout.name = "NotBlank"
        chosen = render._blank_layout(prs)
        # No "blank" name → the first layout without content placeholders
        # (the stock Blank layout, index 6) wins.
        assert chosen is prs.slide_layouts[6]

    def test_blank_layout_last_resort(self):
        """Every layout carries content placeholders → index 6 is returned."""
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        layout = MagicMock()
        layout.name = "Title Slide"
        layout.placeholders = [SimpleNamespace(placeholder_format=SimpleNamespace(
            type="TITLE (1)"
        ))]
        layouts = MagicMock()
        layouts.__iter__.return_value = [layout]
        layouts.__getitem__.return_value = layout
        prs = MagicMock()
        prs.slide_layouts = layouts

        assert render._blank_layout(prs) is layout

    def test_draw_footer_and_notes_on_real_slide(self):
        from pptx import Presentation

        prs = Presentation()
        prs.slide_width = render._SLIDE_W
        prs.slide_height = render._SLIDE_H
        slide = prs.slides.add_slide(prs.slide_layouts[6])

        render._draw_footer(
            slide, pg.BUILTIN_THEMES["modern"], "a very long topic " * 5, 2, 3
        )
        render._set_notes(slide, "Speaker notes text")

        texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
        assert any("…" in t and len(t) <= 60 for t in texts)  # truncated label
        assert "2 / 3" in texts
        assert slide.notes_slide.notes_text_frame.text == "Speaker notes text"

    def test_draw_footer_short_topic_not_truncated(self):
        from pptx import Presentation

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render._draw_footer(slide, pg.BUILTIN_THEMES["corporate"], "short", 1, 2)
        texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
        assert "short" in texts

    def test_set_notes_empty_is_noop(self):
        from pptx import Presentation

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render._set_notes(slide, "")
        assert not slide.has_notes_slide

    def test_add_text_formatting_options(self):
        from pptx import Presentation

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = render._add_text(
            slide,
            render._MARGIN,
            render.Inches(1),
            render.Inches(5),
            render.Inches(1),
            "Styled",
            size=24,
            color=pg._hex("FF0000"),
            font="Georgia",
            bold=True,
            italic=True,
            align="center",
            anchor="middle",
            line_spacing=1.2,
        )
        run = box.text_frame.paragraphs[0].runs[0]
        assert run.text == "Styled"
        assert run.font.size == render.Pt(24)
        assert run.font.bold is True
        assert run.font.italic is True
        assert run.font.name == "Georgia"


# ══════════════════════════════════════════════════════════════════════
# 6. Post-processing XML units
# ══════════════════════════════════════════════════════════════════════

EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"


def _printer_rels_xml(rel_type):
    """A slide .rels part carrying one printerSettings rel (Type=rel_type)
    + one normal rel."""
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{REL}">
  <Relationship Id="rId1" Type="{rel_type}"
    Target="printerSettings/printerSettings1.bin"/>
  <Relationship Id="rId2"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
    Target="slideMasters/slideMaster1.xml"/>
</Relationships>'''.encode()


def _app_xml(slides_count=1):
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="{EP}" xmlns:vt="{VT}">
  <Slides>{slides_count}</Slides><Notes>0</Notes><Words>1</Words>
  <Paragraphs>1</Paragraphs><HiddenSlides>0</HiddenSlides><MMClips>0</MMClips>
  <HeadingPairs><vt:vector size="4" baseType="variant">
    <vt:variant><vt:lpstr>Theme</vt:lpstr></vt:variant>
    <vt:variant><vt:i4>{slides_count}</vt:i4></vt:variant>
    <vt:variant><vt:lpstr>Slide Titles</vt:lpstr></vt:variant>
    <vt:variant><vt:i4>{slides_count}</vt:i4></vt:variant>
  </vt:vector></HeadingPairs>
  <TitlesOfParts><vt:vector size="2" baseType="lpstr">
    <vt:lpstr>Office Theme</vt:lpstr><vt:lpstr>Old</vt:lpstr>
  </vt:vector></TitlesOfParts>
</Properties>""".encode()


def _slides(n, with_notes=False):
    out = []
    for i in range(n):
        slide = pg.Slide()
        slide.title = f"Slide {i + 1}"
        slide.bullets = ["one two", "three"]
        if with_notes:
            slide.notes = "note text"
        out.append(slide)
    return out


class TestFixAppXml:
    def test_resyncs_counts_and_titles(self):
        from lxml import etree

        slides = _slides(3, with_notes=True)
        out = pg._fix_app_xml(_app_xml(slides_count=1), slides, "Corporate")
        tree = etree.fromstring(out)

        assert tree.find(f"{{{EP}}}Slides").text == "3"
        assert tree.find(f"{{{EP}}}Notes").text == "3"
        # Words: 3 titles (2 words each) + 6 bullets (2-3 words) + 3 notes.
        words = int(tree.find(f"{{{EP}}}Words").text)
        assert words == pg._count_words(slides)
        assert tree.find(f"{{{EP}}}Paragraphs").text == str(pg._count_paragraphs(slides))

        vector = tree.find(f"{{{EP}}}TitlesOfParts/{{{VT}}}vector")
        entries = [lp.text for lp in vector.findall(f"{{{VT}}}lpstr")]
        assert entries[0] == "Corporate"
        assert entries[1:] == ["Slide 1", "Slide 2", "Slide 3"]
        assert vector.get("size") == "4"

        hp = tree.find(f"{{{EP}}}HeadingPairs/{{{VT}}}vector")
        variants = hp.findall(f"{{{VT}}}variant")
        assert variants[3].find(f"{{{VT}}}i4").text == "3"

    def test_handles_empty_deck(self):
        from lxml import etree

        out = pg._fix_app_xml(_app_xml(), [], "Modern")
        tree = etree.fromstring(out)
        assert tree.find(f"{{{EP}}}Slides").text == "0"
        vector = tree.find(f"{{{EP}}}TitlesOfParts/{{{VT}}}vector")
        assert [lp.text for lp in vector.findall(f"{{{VT}}}lpstr")] == ["Modern"]


class TestStripXmlParts:
    def test_printer_settings_rels_removed(self):
        from lxml import etree

        out = pg._strip_printer_settings_rels(
            _printer_rels_xml(pg._PRINTER_SETTINGS_REL_TYPE)
        )
        rels = etree.fromstring(out).findall(f"{{{REL}}}Relationship")
        assert [r.get("Id") for r in rels] == ["rId2"]

    def test_bin_content_type_removed(self):
        from lxml import etree

        data = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="{CT}">
  <Default Extension="bin" ContentType="application/vnd.printerSettings"/>
  <Default Extension="xml" ContentType="application/xml"/>
</Types>""".encode()
        out = pg._strip_bin_content_type(data)
        defaults = etree.fromstring(out).findall(f"{{{CT}}}Default")
        assert [d.get("Extension") for d in defaults] == ["xml"]

    def test_bin_content_type_absent_is_noop(self):
        data = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="{CT}"><Default Extension="xml" ContentType="application/xml"/></Types>""".encode()
        out = pg._strip_bin_content_type(data)
        assert b'Extension="xml"' in out
        assert b'Extension="bin"' not in out


# ══════════════════════════════════════════════════════════════════════
# 7. Rendering e2e (real .pptx files in tmp dirs)
# ══════════════════════════════════════════════════════════════════════


class TestRenderDeck:
    @pytest.mark.parametrize("theme_slug", pg.AVAILABLE_TEMPLATES)
    def test_each_builtin_theme_renders_valid_deck(self, tmp_path, theme_slug):
        from pptx import Presentation

        slides = pg._parse_slides(SAMPLE_MD)
        out = tmp_path / f"{theme_slug}.pptx"
        pg._build_pptx(slides, pg.BUILTIN_THEMES[theme_slug], "Topic", out)

        assert out.exists()
        reopened = Presentation(str(out))
        assert len(reopened.slides) == len(slides)
        assert reopened.slide_width == render._SLIDE_W
        assert reopened.slide_height == render._SLIDE_H
        # Notes survive the round trip.
        assert reopened.slides[0].notes_slide.notes_text_frame.text == (
            "Opening notes here."
        )
        # Post-processing stripped the Windows printerSettings part.
        names = zipfile.ZipFile(out).namelist()
        assert not any("printerSettings" in n for n in names)
        rels = zipfile.ZipFile(out).read("ppt/_rels/presentation.xml.rels")
        assert b"printerSettings" not in rels
        # The first slide uses the title design, not a bullet list.
        texts = [s.text_frame.text for s in reopened.slides[0].shapes if s.has_text_frame]
        assert "Deck Title" in texts
        assert not any(text.startswith(("▪", "•")) for text in texts)
        # app.xml was resynced with the real slide count.
        app_xml = zipfile.ZipFile(out).read("docProps/app.xml").decode()
        assert f"<Slides>{len(slides)}</Slides>" in app_xml

    def test_build_pptx_survives_postprocess_failure(self, tmp_path):
        slides = pg._parse_slides("# Title\n- a")
        out = tmp_path / "deck.pptx"
        with patch.object(pg, "_post_process_pptx", side_effect=OSError("zip busy")):
            pg._build_pptx(slides, pg.BUILTIN_THEMES["modern"], "Topic", out)
        assert out.exists()

        from pptx import Presentation

        assert len(Presentation(str(out)).slides) == len(slides)

    def test_render_deck_with_section_and_closing_slides(self, tmp_path):
        from pptx import Presentation

        slides = pg._parse_slides(SAMPLE_MD)
        out = tmp_path / "structure.pptx"
        pg._render_deck(slides, pg.BUILTIN_THEMES["elegant"], "Structure", out)

        reopened = Presentation(str(out))
        assert len(reopened.slides) == 4
        # Every slide got a background fill and at least one shape.
        for slide in reopened.slides:
            assert len(slide.shapes) >= 1

    def test_content_slide_without_bullets_renders(self, tmp_path):
        """A title-only content slide (no bullets, no notes) still renders."""
        from pptx import Presentation

        slides = pg._parse_slides("# Deck\n\n---\n\n# Only a title")
        assert slides[1].bullets == []
        out = tmp_path / "titleonly.pptx"
        pg._build_pptx(slides, pg.BUILTIN_THEMES["modern"], "Topic", out)
        assert len(Presentation(str(out)).slides) == 2

    def test_build_pptx_warns_on_slide_count_mismatch(self, tmp_path):
        slides = pg._parse_slides("# A\n- x\n\n---\n\n# B\n- y")
        out = tmp_path / "mismatch.pptx"
        real_render = pg._render_deck

        def render_only_first(slides_, theme, topic, output_path):
            real_render(slides_[:1], theme, topic, output_path)

        with patch.object(pg, "_render_deck", side_effect=render_only_first):
            pg._build_pptx(slides, pg.BUILTIN_THEMES["modern"], "Topic", out)
        # The file exists but holds fewer slides than expected (logged).
        assert out.exists()

    def test_build_pptx_warns_when_reopen_fails(self, tmp_path):
        slides = pg._parse_slides("# A")
        out = tmp_path / "bad.pptx"
        with patch.object(
            pg, "_render_deck", lambda *args: out.write_bytes(b"garbage")
        ):
            pg._build_pptx(slides, pg.BUILTIN_THEMES["modern"], "Topic", out)
        # Non-fatal: the (garbage) file still exists after the warning.
        assert out.exists()


# ══════════════════════════════════════════════════════════════════════
# 8. LLM flow (mocked providers)
# ══════════════════════════════════════════════════════════════════════


class TestGenerateSlideMarkdown:
    @pytest.mark.asyncio
    async def test_happy_path(self):
        chat = AsyncMock(
            return_value={"message": {"role": "assistant", "content": "# T\n- a"}}
        )
        with (
            patch(
                "app.services.artifacts.pptx_gen.model_prefs.resolve_task_model",
                AsyncMock(return_value="test-model"),
            ),
            patch("app.services.artifacts.pptx_gen.providers.chat_once", chat),
        ):
            content, _ = await pg._generate_slide_markdown("My Topic", None)

        assert content == "# T\n- a"
        chat.assert_awaited_once()
        args, kwargs = chat.await_args
        assert args[0] == "test-model"
        assert args[1][0]["role"] == "system"
        assert "Topic: My Topic" in args[1][1]["content"]
        assert "Generate the slide deck now." in args[1][1]["content"]
        assert kwargs["think"] is False

    @pytest.mark.asyncio
    async def test_outline_included_in_user_content(self):
        chat = AsyncMock(return_value={"message": {"content": "# T"}})
        with (
            patch(
                "app.services.artifacts.pptx_gen.model_prefs.resolve_task_model",
                AsyncMock(return_value="m"),
            ),
            patch("app.services.artifacts.pptx_gen.providers.chat_once", chat),
        ):
            await pg._generate_slide_markdown("T", "Intro; Close")
        user_content = chat.await_args.args[1][1]["content"]
        assert "Suggested outline" in user_content
        assert "Intro; Close" in user_content

    @pytest.mark.asyncio
    async def test_explicit_model_skips_task_resolution(self):
        resolve = AsyncMock(return_value="should-not-be-used")
        with (
            patch("app.services.artifacts.pptx_gen.model_prefs.resolve_task_model", resolve),
            patch(
                "app.services.artifacts.pptx_gen.providers.chat_once",
                AsyncMock(return_value={"message": {"content": "# T"}}),
            ),
        ):
            content, _ = await pg._generate_slide_markdown("T", None, model="explicit")
        assert content == "# T"
        resolve.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_request_sources_and_length_reach_the_writer(self):
        chat = AsyncMock(
            return_value={"message": {"content": "# T"}, "done_reason": "length"}
        )
        evidence = [
            {"evidence_kind": "retrieved_source", "text": "Revenue was 42M"},
            {"evidence_kind": "generated_draft", "text": "Saved report text"},
            {"evidence_kind": "outline_only", "text": "Only headings"},
        ]
        with patch("app.services.artifacts.pptx_gen.providers.chat_once", chat):
            _, cut_off = await pg._generate_slide_markdown(
                "T",
                None,
                model="m",
                user_request="Five slides for the board",
                evidence=evidence,
                slide_count=5,
            )
        assert cut_off is True
        system, sources, request = [m["content"] for m in chat.await_args.args[1]]
        assert "Source-grounded slides" in system
        assert "Revenue was 42M" in sources and "Saved report text" in sources
        assert "Only headings" not in sources
        assert "Five slides for the board" in request
        assert "exactly 5 slides" in request
        assert "- Slide 3: content\n- Slide 4: the key takeaways\n- Slide 5: the sources" in request

    @pytest.mark.parametrize(
        "title, expected",
        [
            ("# 2/6 Shade", "# Shade"),
            ("## Slide 3/6: Costs", "## Costs"),
            ("# Shade / 2/6", "# Shade"),
            ("# Shade (2/6)", "# Shade"),
            ("# Support 24/7", "# Support 24/7"),
            ("# 1/2 of teams", "# 1/2 of teams"),
            ("- 2/6 of teams", "- 2/6 of teams"),
        ],
    )
    def test_slide_counters_are_removed_from_titles(self, title, expected):
        text = f"{title}\n- a\n---\n# Next"
        assert pg._strip_slide_numbers(text, 6) == f"{expected}\n- a\n---\n# Next"

    def test_length_names_every_slide(self):
        plan = pg._length_instruction(4, 25, False)
        assert "1: the cover\n- Slide 2: content\n- Slide 3: content\n- Slide 4: the key" in plan
        assert pg._length_instruction(3, 25, True).endswith("counting every slide.")
        assert "8 to 15" in pg._length_instruction(None, 25, False)

    @pytest.mark.asyncio
    async def test_fenced_markdown_unwrapped(self):
        fenced = "```markdown\n# Title\n- bullet\n```"
        with (
            patch(
                "app.services.artifacts.pptx_gen.model_prefs.resolve_task_model",
                AsyncMock(return_value="m"),
            ),
            patch(
                "app.services.artifacts.pptx_gen.providers.chat_once",
                AsyncMock(return_value={"message": {"content": fenced}}),
            ),
        ):
            content, _ = await pg._generate_slide_markdown("T", None)
        assert content == "# Title\n- bullet"

    @pytest.mark.asyncio
    async def test_empty_content_raises(self):
        with (
            patch(
                "app.services.artifacts.pptx_gen.model_prefs.resolve_task_model",
                AsyncMock(return_value="m"),
            ),
            patch(
                "app.services.artifacts.pptx_gen.providers.chat_once",
                AsyncMock(return_value={"message": {"content": "   "}}),
            ),
        ):
            with pytest.raises(RuntimeError, match="empty presentation content"):
                await pg._generate_slide_markdown("T", None)

    @pytest.mark.asyncio
    async def test_no_model_configured_raises(self):
        with patch(
            "app.services.artifacts.pptx_gen.model_prefs.resolve_task_model",
            AsyncMock(return_value=""),
        ):
            with pytest.raises(RuntimeError, match="No LLM model configured"):
                await pg._generate_slide_markdown("T", None)


# ══════════════════════════════════════════════════════════════════════
# 9. Public API — generate_presentation
# ══════════════════════════════════════════════════════════════════════


class TestGeneratePresentation:
    @pytest.mark.asyncio
    async def test_happy_path_contract(self, reports_dir, no_libreoffice):
        markdown_mock = AsyncMock(return_value=(SAMPLE_MD, False))
        with patch.object(pg, "_generate_slide_markdown", markdown_mock):
            result = await pg.generate_presentation(
                "My Great Topic!", outline="A; B", template="modern"
            )

        markdown_mock.assert_awaited_once()
        assert markdown_mock.await_args.args == ("My Great Topic!", "A; B")
        assert markdown_mock.await_args.kwargs["max_slides"] == pg.MAX_SLIDES
        assert result["warnings"] == []
        assert result["type"] == "presentation"
        assert result["format"] == "pptx"
        assert result["template"] == "modern"
        assert result["slide_count"] == 4
        assert result["filename"] == "My_Great_Topic.pptx"
        assert result["file_path"] == f"reports/{result['report_id']}.pptx"
        assert result["download_url"] == f"/api/reports/{result['report_id']}/download"
        assert result["thumbnail_url"] == (
            f"/api/reports/{result['report_id']}/thumbnail"
        )
        assert result["created_at"] > 0

        saved = reports_dir / f"{result['report_id']}.pptx"
        assert saved.exists() and saved.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_default_template_when_none_requested(
        self, reports_dir, no_libreoffice
    ):
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
        ):
            result = await pg.generate_presentation("Topic")
        assert result["template"] == pg.DEFAULT_TEMPLATE
        assert result["slide_count"] == 1

    @pytest.mark.asyncio
    async def test_unknown_template_falls_back(self, reports_dir, no_libreoffice):
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
        ):
            result = await pg.generate_presentation("Topic", template="no-such-theme")
        assert result["template"] == pg.DEFAULT_TEMPLATE

    @pytest.mark.asyncio
    async def test_max_slides_cap(self, reports_dir, no_libreoffice):
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=(SAMPLE_MD, False))
        ):
            result = await pg.generate_presentation("Topic", max_slides=2)
        assert result["slide_count"] == 2
        assert "from 4 to 2" in result["warnings"][0]
        # The ending is kept, and the saved source matches the rendered deck.
        sidecar = (reports_dir / f"{result['report_id']}.source.json").read_text()
        source = json.loads(sidecar)["source"]
        assert [s.title for s in pg._parse_slides(source)] == ["Deck Title", "Thank You"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "evidence, bullet, warned",
        [
            (None, "Sales grew 40%", True),
            (None, "Sales grew", False),
            ([{"text": "Sales grew 40%"}], "Sales grew 40%", False),
        ],
    )
    async def test_figures_without_sources_are_flagged(
        self, reports_dir, no_libreoffice, evidence, bullet, warned
    ):
        deck = f"# Review 2026\n---\n# Sales\n- {bullet}"
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=(deck, False))
        ):
            result = await pg.generate_presentation("Topic", evidence=evidence)
        assert any("No sources" in text for text in result["warnings"]) is warned

    @pytest.mark.asyncio
    async def test_cut_off_slide_is_dropped_and_reported(
        self, reports_dir, no_libreoffice
    ):
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=(SAMPLE_MD, True))
        ):
            result = await pg.generate_presentation("Topic", slide_count=4)
        assert result["slide_count"] == 3
        assert "output limit" in result["warnings"][0]
        assert "4 slides were requested, 3 were made" in result["warnings"][1]

    @pytest.mark.asyncio
    async def test_falsy_max_slides_uses_default_cap(self, reports_dir, no_libreoffice):
        # 0 is falsy → the MAX_SLIDES default cap applies (SAMPLE_MD: 4).
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=(SAMPLE_MD, False))
        ):
            result = await pg.generate_presentation("Topic", max_slides=0)
        assert result["slide_count"] == 4

    @pytest.mark.asyncio
    async def test_no_slides_parsed_raises(self, reports_dir, no_libreoffice):
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=("", False))
        ):
            with pytest.raises(RuntimeError, match="No slides parsed"):
                await pg.generate_presentation("Topic")

    @pytest.mark.asyncio
    async def test_llm_failure_propagates(self, reports_dir, no_libreoffice):
        with patch.object(
            pg,
            "_generate_slide_markdown",
            AsyncMock(side_effect=RuntimeError("LLM down")),
        ):
            with pytest.raises(RuntimeError, match="LLM down"):
                await pg.generate_presentation("Topic")

    @pytest.mark.asyncio
    async def test_model_forwarded_to_markdown_step(self, reports_dir, no_libreoffice):
        markdown_mock = AsyncMock(return_value=("# T\n- a", False))
        with patch.object(pg, "_generate_slide_markdown", markdown_mock):
            await pg.generate_presentation("Topic", model="override-model")
        assert markdown_mock.await_args.kwargs["model"] == "override-model"

    @pytest.mark.asyncio
    async def test_thumbnail_generated_when_libreoffice_available(self, reports_dir):
        thumbnail = AsyncMock(return_value=True)
        with (
            patch.object(
                pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
            ),
            patch(
                "app.services.documents.libreoffice.is_available",
                return_value=True,
            ),
            patch(
                "app.services.documents.previews.generate_and_cache_thumbnail",
                thumbnail,
            ),
        ):
            result = await pg.generate_presentation("Topic")

        thumbnail.assert_awaited_once()
        args, kwargs = thumbnail.await_args
        assert args[0].name == f"{result['report_id']}.pptx"
        assert args[1].name == f"{result['report_id']}_thumb.jpg"
        assert kwargs["max_width"] == 400

    @pytest.mark.asyncio
    async def test_thumbnail_failure_is_non_fatal(self, reports_dir):
        with (
            patch.object(
                pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
            ),
            patch(
                "app.services.documents.libreoffice.is_available",
                return_value=True,
            ),
            patch(
                "app.services.documents.previews.generate_and_cache_thumbnail",
                AsyncMock(side_effect=RuntimeError("soffice crashed")),
            ),
        ):
            result = await pg.generate_presentation("Topic")
        assert result["slide_count"] == 1
        assert (reports_dir / f"{result['report_id']}.pptx").exists()

    @pytest.mark.asyncio
    async def test_thumbnail_cached_false_retries_on_demand(self, reports_dir):
        """A thumbnail that returns False logs a retry-later and moves on."""
        with (
            patch.object(
                pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
            ),
            patch(
                "app.services.documents.libreoffice.is_available",
                return_value=True,
            ),
            patch(
                "app.services.documents.previews.generate_and_cache_thumbnail",
                AsyncMock(return_value=False),
            ),
        ):
            result = await pg.generate_presentation("Topic")
        assert result["slide_count"] == 1

    @pytest.mark.asyncio
    async def test_file_not_created_raises(self, reports_dir, no_libreoffice):
        with (
            patch.object(
                pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
            ),
            patch.object(pg, "_build_pptx", lambda *args, **kwargs: None),
        ):
            with pytest.raises(RuntimeError, match="PPTX file was not created"):
                await pg.generate_presentation("Topic")


# ══════════════════════════════════════════════════════════════════════
# 10. DB template helpers
# ══════════════════════════════════════════════════════════════════════


class TestDbTemplateHelpers:
    @pytest.mark.asyncio
    async def test_slugs_from_db(self):
        with _db_patch(rows=[("corp",), ("brand-x",)]):
            assert await pg._get_available_templates_from_db() == ["corp", "brand-x"]

    @pytest.mark.asyncio
    async def test_empty_db_falls_back_to_builtins(self):
        with _db_patch(rows=[]):
            assert await pg._get_available_templates_from_db() == pg.AVAILABLE_TEMPLATES

    @pytest.mark.asyncio
    async def test_db_error_falls_back_to_builtins(self):
        with _db_patch(error=RuntimeError("no database")):
            assert await pg._get_available_templates_from_db() == pg.AVAILABLE_TEMPLATES

    @pytest.mark.asyncio
    async def test_descriptions_from_db(self):
        rows = [("corp", "Navy blue"), ("modern", None)]
        with _db_patch(rows=rows):
            result = await pg._get_templates_with_descriptions()
        assert result == [("corp", "Navy blue"), ("modern", "")]

    @pytest.mark.asyncio
    async def test_empty_descriptions_fall_back_to_catalog(self):
        with _db_patch(rows=[]):
            result = await pg._get_templates_with_descriptions()
        assert ("corporate", "Corporate — Clean white slides with a navy cover and blue accents") in result

    @pytest.mark.asyncio
    async def test_descriptions_db_error_falls_back(self):
        with _db_patch(error=RuntimeError("down")):
            result = await pg._get_templates_with_descriptions()
        assert [slug for slug, _ in result] == pg.AVAILABLE_TEMPLATES


# ── misc ────────────────────────────────────────────────────────────


class TestLogHelper:
    def test_log_formats_args(self, capsys):
        pg._log("hello %s", "world")
        assert "[pptx_gen] hello world" in capsys.readouterr().out

    def test_log_survives_bad_format(self, capsys):
        pg._log("value=%d", "NaN")
        assert "NaN" in capsys.readouterr().out




class TestGetReportsDir:
    def test_uses_central_storage(self, monkeypatch, tmp_path):
        monkeypatch.setattr(pg.settings, "REALOPEN_DATA_DIR", str(tmp_path))
        assert pg._get_reports_dir() == tmp_path / "reports"
        assert (tmp_path / "reports").is_dir()

    def test_invalid_explicit_storage_is_not_redirected(self, monkeypatch, tmp_path):
        blocked = tmp_path / "blocked"
        blocked.write_text("retain")
        monkeypatch.setattr(pg.settings, "REALOPEN_DATA_DIR", str(blocked))
        with pytest.raises(OSError):
            pg._get_reports_dir()
        assert blocked.read_text() == "retain"


def test_uuid_result_ids_are_unique(reports_dir, no_libreoffice):
    """Two generations produce distinct report ids (sanity for the flow)."""
    import asyncio

    async def run():
        with patch.object(
            pg, "_generate_slide_markdown", AsyncMock(return_value=("# T\n- a", False))
        ):
            one = await pg.generate_presentation("Topic")
            two = await pg.generate_presentation("Topic")
        return one, two

    one, two = asyncio.run(run())
    assert one["report_id"] != two["report_id"]
    assert uuid.UUID(one["report_id"])
    assert uuid.UUID(two["report_id"])


def test_figures_missing_from_the_sources_are_listed():
    slides = pg._parse_slides(
        "# Trees in 2024\n\n---\n\n# Cooling\n"
        "- **11–25°C** cooler, over 3 steps\n- Up to **34%** less heat\n"
        "- Cities are 2–5°C warmer\n- $1,200 per tree\n- 1,500 trees near CO2 sensors\n"
        "\n> Read https://example.org/99 and expect 34% less.\n\n---\n\n"
        "# Code\n```python\nprint(777)\n```\n\n---\n\n# Sources\n- Report, page 88"
    )
    known = "A 2024 study of 1500 trees: shaded surfaces are 11–25°C cooler."
    assert pg.unsupported_figures(pg._slide_passages(slides), known) == [
        "34% (slide 2)",
        "2–5°C (slide 2)",
        "$1,200 (slide 2)",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("figure, warned", [("25%", False), ("34%", True)])
async def test_the_user_is_told_about_unsupported_figures(
    monkeypatch, tmp_path, figure, warned
):
    async def write(*_args, **_kwargs):
        return f"# Trees\n\n---\n\n# Shade\n- Up to {figure} cooler\n- Less glare", False

    monkeypatch.setattr(pg, "_generate_slide_markdown", write)
    monkeypatch.setattr(pg, "_get_reports_dir", lambda: tmp_path)
    result = await pg.generate_presentation(
        "Trees", evidence=[{"text": "Shade is 25% cooler."}]
    )
    assert any("34% (slide 2)" in note for note in result["warnings"]) is warned


_EXTRA_SLIDE_DECK = """# Trees and heat
Why shade matters

---

# Shade
- Shaded ground is 11°C cooler
- Glare drops

> Source: example.org/trees

---

# Evaporation
- Leaves release water
- Air cools down

---

# Planting plan for the next years
- Start with the streets that have the least shade today
- Water young trees through their first three summers

---

# Key takeaways
- Plant early
- Keep old trees

---

## Sources

---

# Sources
- https://example.org/trees
"""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply, titles",
    [
        ("# How trees cool\n- Shade is 11°C cooler\n- Leaves release water", True),
        ("```markdown\n# How trees cool\n- Shade cools\n- Leaves too\n> See example.org/trees.\n```", True),
        # An invented figure or link, two slides, no content, no reply: keep both.
        ("# How trees cool\n- Shade cools\n- Leaves too\n> See other.org/trees.", False),
        ("# How trees cool\n- Shade is 34% cooler\n- Leaves release water", False),
        ("# Shade\n- One\n- Two\n\n---\n\n# Water\n- One\n- Two", False),
        ("# How trees cool", False),
        (RuntimeError("model stopped"), False),
    ],
)
async def test_extra_slides_are_combined(no_redraw, monkeypatch, tmp_path, reply, titles):
    chat = AsyncMock(
        side_effect=[reply if isinstance(reply, Exception) else {"message": {"content": reply}}] * 3
    )
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    monkeypatch.setattr(
        pg, "_generate_slide_markdown", AsyncMock(return_value=(_EXTRA_SLIDE_DECK, False))
    )
    monkeypatch.setattr(pg, "_get_reports_dir", lambda: tmp_path)
    saved = []
    monkeypatch.setattr(pg, "capture_source", lambda *args: saved.append(args[2]))

    result = await pg.generate_presentation("Trees", model="m", slide_count=5)

    # The shortest neighbours are combined, never the cover or the ending.
    sent = chat.await_args_list[0].args[1][1]["content"]
    assert "# Shade" in sent and "# Evaporation" in sent and "Planting" not in sent
    middle = ["How trees cool"] if titles else ["Shade", "Evaporation"]
    assert [slide.title for slide in pg._parse_slides(saved[0])] == [
        "Trees and heat",
        *middle,
        "Planting plan for the next years",
        "Key takeaways",
        "Sources",
    ]
    assert any("were requested" in note for note in result["warnings"]) is not titles


@pytest.mark.asyncio
async def test_another_pair_is_combined_when_the_first_reply_is_not_usable(monkeypatch):
    parts = ["# Cover\nIntro", *(f"# Part {n}\n- {'word ' * n}\n- Two" for n in range(1, 5))]
    parts.append("# Key takeaways\n- One\n- Two")
    # The second reply is a paragraph, which is shown as a list.
    replies = ["# Only a title", "# Parts\nTrees give shade. Leaves release water."]
    chat = AsyncMock(side_effect=[{"message": {"content": reply}} for reply in replies])
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    result = await pg._combine_extra_slides(parts, 5, "m")
    assert [slide.title for slide in pg._parse_slides("\n---\n".join(result))] == [
        "Cover",
        "Part 1",
        "Parts",
        "Part 4",
        "Key takeaways",
    ]


@pytest.mark.asyncio
async def test_combining_stops_after_a_few_unusable_replies(monkeypatch):
    parts = ["# Cover\nIntro", *(f"# Part {n}\n- One\n- Two" for n in range(1, 8))]
    chat = AsyncMock(return_value={"message": {"content": "# Only a title"}})
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    assert await pg._combine_extra_slides(parts, 7, "m") == parts
    sent = [call.args[1][1]["content"] for call in chat.await_args_list]
    assert len(sent) == len(set(sent)) == 1 + pg.MAX_COMBINE_RETRIES


@pytest.mark.asyncio
async def test_a_much_longer_deck_is_not_combined(monkeypatch):
    chat = AsyncMock()
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    parts = [f"# Slide {n}\n- One\n- Two" for n in range(12)]
    assert await pg._combine_extra_slides(parts, 6, "m") == parts
    chat.assert_not_awaited()


def _content(*titles):
    return "\n\n---\n\n".join(f"# {title}\n- Un\n- Deux\n> Note." for title in titles)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "draft, replies, expected",
    [
        # The rest is requested again until the deck is complete.
        (
            ["Café", "Origine", "Commerce"],
            [_content("Café", "4: Culture"), _content("5/5 Points clés")],
            ["Café", "Origine", "Commerce", "Culture", "Points clés"],
        ),
        # New slides go before an ending that is already there.
        (
            ["Café", "Origine", "Points clés", "Sources"],
            [_content("Commerce")],
            ["Café", "Origine", "Commerce", "Points clés", "Sources"],
        ),
        # Too many slides: the ending is kept.
        (
            ["Café", "Origine", "Commerce"],
            [_content("Culture", "Marques", "Points clés")],
            ["Café", "Origine", "Commerce", "Culture", "Points clés"],
        ),
        # Nothing usable: the deck stays as it is, and the user is told.
        (["Café", "Origine", "Prix"], [_content("Origine")], ["Café", "Origine", "Prix"]),
        (["Café", "Origine", "Prix"], [RuntimeError("stopped")], ["Café", "Origine", "Prix"]),
    ],
)
async def test_missing_slides_are_written(no_redraw, monkeypatch, tmp_path, draft, replies, expected):
    chat = AsyncMock(
        side_effect=[
            reply if isinstance(reply, Exception) else {"message": {"content": reply}}
            for reply in [_content(*draft), *replies]
        ]
    )
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    monkeypatch.setattr(pg, "_get_reports_dir", lambda: tmp_path)
    saved = []
    monkeypatch.setattr(pg, "capture_source", lambda *args: saved.append(args[2]))

    result = await pg.generate_presentation(
        "Café", model="m", slide_count=5, user_request="Fais une présentation"
    )

    assert [slide.title for slide in pg._parse_slides(saved[0])] == expected
    assert chat.await_count == 1 + len(replies)
    follow_up = chat.await_args_list[1].args[1][1]["content"]
    assert f"ONLY the {5 - len(draft)} missing slides" in follow_up
    assert "# Origine" in follow_up and "Fais une présentation" in follow_up
    told = [note for note in result["warnings"] if "were requested" in note]
    assert bool(told) is (len(expected) != 5)
    assert all("not a limit of the tool" in note for note in told)


@pytest.mark.parametrize(
    "bullets, title",
    [
        ("- Le café est une boisson pour les amis\n- La récolte et le commerce", "Points clés"),
        ("- Der Kaffee ist ein Getränk für die Familie", "Das Wichtigste"),
        ("- القهوة مشروب شائع في العالم", "أهم النقاط"),
        ("- The history of coffee is a story of trade in the Middle East", "Key takeaways"),
        ("- Visit Las Vegas and Los Angeles\n- Eat in El Paso", "Key takeaways"),
    ],
)
def test_the_ending_title_follows_the_language_of_the_deck(bullets, title):
    parts = pg._translate_ending([f"# Café\n{bullets}", f"# Key takeaways\n{bullets}"])
    assert parts[0].startswith("# Café") and parts[1].startswith(f"# {title}\n")
    assert pg._is_closing_slide(pg._parse_slides(parts[1])[0], 4, 5)


_COSTS = (
    "# Costs\n- Heat pumps cost £10,000 to install and gas boilers £3,700\n"
    "- Heat pumps cost £782 a year and gas boilers £664\n\n> Say that prices vary."
)
_PLAIN_DECK = [
    "# Heating\nTwo systems",
    _COSTS,
    "# Systems\n- Pumps move warmth\n- Boilers burn gas\n> Note.",
    "# Choice\n- Look at your home\n- Compare grants",
    "# Key takeaways\n- Compare first\n- Then decide",
]
_COST_TABLE = (
    "| Cost | Heat pumps | Gas boilers |\n|---|---|---|\n"
    "| Install | £10,000 | £3,700 |\n| Per year | £782 | £664 |"
)


def _editor(table, labels):
    async def chat(model, messages, **kwargs):
        is_table = messages[0]["content"] == pg.get_prompt("pptx_table")
        return {"message": {"content": table if is_table else labels}}

    return chat


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "table, accepted",
    [
        (_COST_TABLE, True),
        (f"```markdown\n{_COST_TABLE}\n```", True),
        ("NONE", False),
        # An empty cell, words, a new or repeated figure, an unknown column.
        (_COST_TABLE.replace("£782", "-"), False),
        (_COST_TABLE.replace("£782", "Low"), False),
        (_COST_TABLE.replace("£782", "£650"), False),
        (_COST_TABLE.replace("£782", "£664"), False),
        (_COST_TABLE.replace("Gas boilers", "Oil boilers"), False),
    ],
)
async def test_figures_of_a_plain_deck_become_a_table(monkeypatch, table, accepted):
    monkeypatch.setattr(pg.providers, "chat_once", _editor(table, "1. One\n2. Two"))
    result = await pg._vary_plain_deck(_PLAIN_DECK, "m")
    slide = pg._parse_slides(result[1])[0]
    assert (slide.title, slide.notes) == ("Costs", "Say that prices vary.")
    assert bool(slide.tables) is accepted
    if not accepted:
        # The bullets are kept word for word behind their label.
        before = pg._parse_slides(_COSTS)[0].bullets
        assert slide.bullets == [f"One: {before[0]}", f"Two: {before[1]}"]
    assert [result[n] for n in (0, 4)] == [_PLAIN_DECK[n] for n in (0, 4)]
    assert sum(before != after for before, after in zip(_PLAIN_DECK, result)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "labels",
    ["1. Same\n2. Same", "1. Only one", "1. Costs 40%\n2. Two", "1. A: b\n2. Two", "", "x" * 50],
)
async def test_unusable_labels_keep_the_bullets(monkeypatch, labels):
    monkeypatch.setattr(pg.providers, "chat_once", _editor("NONE", labels))
    assert await pg._vary_plain_deck(_PLAIN_DECK, "m") == _PLAIN_DECK


@pytest.mark.asyncio
async def test_a_deck_with_varied_layouts_is_not_redrawn(monkeypatch):
    chat = AsyncMock()
    monkeypatch.setattr(pg.providers, "chat_once", chat)
    parts = [*_PLAIN_DECK[:2], "# Systems\n- Pumps: move warmth\n- Boilers: burn gas", *_PLAIN_DECK[3:]]
    assert await pg._vary_plain_deck(parts, "m") == parts
    chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_bullets_that_already_have_a_label_are_not_labelled_again(monkeypatch):
    monkeypatch.setattr(pg.providers, "chat_once", _editor("NONE", "1. One\n2. Two"))
    sourced = "# Systems\n- Pumps move warmth\n- Source: energy survey (example.org)"
    parts = [*_PLAIN_DECK[:2], sourced, *_PLAIN_DECK[3:]]
    result = await pg._vary_plain_deck(parts, "m")
    assert result[2] == sourced and result[1] != parts[1] and result[3] != parts[3]


@pytest.mark.asyncio
async def test_sub_points_are_not_flattened_by_the_redraw(monkeypatch):
    monkeypatch.setattr(pg.providers, "chat_once", _editor("NONE", "1. One\n2. Two"))
    nested = "# Systems\n- Pumps: move warmth\n  - Boilers: burn gas"
    parts = [*_PLAIN_DECK[:2], nested, *_PLAIN_DECK[3:]]
    result = await pg._vary_plain_deck(parts, "m")
    assert result[2] == nested and result[1] != parts[1] and result[3] != parts[3]


@pytest.mark.asyncio
@pytest.mark.parametrize("table", ["NONE", _COST_TABLE])
async def test_the_line_above_the_bullets_is_kept(monkeypatch, table):
    monkeypatch.setattr(pg.providers, "chat_once", _editor(table, "1. One\n2. Two"))
    slide = _COSTS.replace("# Costs\n", "# Costs\nWhat both systems cost today.\n\n")
    parts = [_PLAIN_DECK[0], slide, *_PLAIN_DECK[2:]]
    assert pg._parse_slides(slide)[0].lead == "What both systems cost today."
    result = pg._parse_slides((await pg._vary_plain_deck(parts, "m"))[1])[0]
    assert result.lead == "What both systems cost today."
    assert result.notes == "Say that prices vary."
    assert bool(result.tables) is (table != "NONE")
    assert result.tables or result.bullets[0].startswith("One: ")


@pytest.mark.asyncio
async def test_paragraphs_are_redrawn_as_labelled_sentences(monkeypatch):
    monkeypatch.setattr(pg.providers, "chat_once", _editor("NONE", "1. One\n2. Two"))
    paragraph = "# {}\nPumps move warmth. Boilers burn gas.\n> Note."
    parts = [_PLAIN_DECK[0], *(paragraph.format(t) for t in "ABC"), _PLAIN_DECK[4]]
    result = await pg._vary_plain_deck(parts, "m")
    changed = [part for before, part in zip(parts, result) if before != part]
    assert len(changed) == 2
    for part in changed:
        slide = pg._parse_slides(part)[0]
        assert slide.bullets == ["One: Pumps move warmth.", "Two: Boilers burn gas."]
        assert slide.notes == "Note."


@pytest.fixture
def no_redraw(monkeypatch):
    """Keep the layout step out of tests about the number of slides."""
    monkeypatch.setattr(pg, "_vary_plain_deck", AsyncMock(side_effect=lambda parts, _model: parts))


def _draft(count, body="- Un\n- Deux"):
    titles = [f"Partie {n}" for n in range(1, count - 1)]
    return "\n---\n".join(
        ["# Café\nHistoire", *(f"# {title}\n{body}" for title in titles), "# Points clés\n- Un\n- Deux"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first, second, calls, kept",
    [
        # Nearly empty slides: the better of two drafts is kept.
        (_draft(6, "Une phrase."), _draft(6), 2, "- Deux"),
        (_draft(6, "Une phrase."), _draft(6, "Une autre."), 2, "Une phrase."),
        (_draft(6, "Une phrase."), RuntimeError("model stopped"), 2, "Une phrase."),
        # Fewer than half of the slides: a complete second draft is better.
        (_draft(3, "- Court\n- Bref"), _draft(6), 2, "- Deux"),
        # A usable draft is never written twice, even when it is made of paragraphs.
        (_draft(6, "Une phrase ici. Une autre phrase."), None, 1, "Une autre phrase."),
        (_draft(6), None, 1, "- Deux"),
        (_draft(6).replace("- Un\n- Deux", "Une phrase.", 1), None, 1, "- Deux"),
    ],
)
async def test_a_thin_draft_is_written_again(no_redraw, monkeypatch, tmp_path, first, second, calls, kept):
    write = AsyncMock(
        side_effect=[
            draft if isinstance(draft, Exception) else (draft, False) for draft in (first, second)
        ]
    )
    monkeypatch.setattr(pg, "_generate_slide_markdown", write)
    monkeypatch.setattr(pg, "_get_reports_dir", lambda: tmp_path)
    saved = []
    monkeypatch.setattr(pg, "capture_source", lambda *args: saved.append(args[2]))
    result = await pg.generate_presentation("Café", model="m", slide_count=6)
    assert write.await_count == calls
    assert result["slide_count"] == 6
    assert kept in saved[0].split("\n---\n")[2]

"""Slide layouts: nothing the writer wrote is lost, and it stays on the slide."""

import dataclasses

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.prompts import get_prompt
from app.services.artifacts import pptx_gen, pptx_render
from app.services.artifacts.pptx_slides import _parse_slides, point_level

COVER = "# Deck\nA short subtitle\n---\n"


def draw(tmp_path, markdown, theme="corporate"):
    slides = _parse_slides(markdown)
    path = tmp_path / "deck.pptx"
    theme = pptx_gen.BUILTIN_THEMES[theme] if isinstance(theme, str) else theme
    pptx_gen._build_pptx(slides, theme, "Topic", path)
    return Presentation(str(path))


def texts(slide):
    found = [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]
    for shape in slide.shapes:
        if shape.has_table:
            found += [cell.text for row in shape.table.rows for cell in row.cells]
    return "\n".join(found)


def test_tables_columns_code_and_figures_are_parsed():
    table, columns, code, figures = _parse_slides(
        "# Costs\n| Item | Price |\n|:---|---:|\n| **Desk** | 40 |\n---\n"
        "# Compare\n### Office\n- Fast\n### Remote\n- Cheap\n---\n"
        "# Code\n```python\n# not a title\nif x:\n    > y\n```\n---\n"
        "# Numbers\n- **42%** of teams\n- **€11k**: saved per desk"
    )
    assert table.tables == [[["Item", "Price"], ["Desk", "40"]]]
    assert columns.columns == [("Office", ["Fast"]), ("Remote", ["Cheap"])]
    assert code.title == "Code"
    assert code.code == ["# not a title\nif x:\n    > y"]
    assert figures.figures == [("42%", "of teams"), ("€11k", "saved per desk")]


def test_bold_words_are_not_key_figures():
    (slide,) = _parse_slides("# T\n- **Isolation** is a risk\n- **42%** agree")
    assert slide.figures == []
    assert slide.bullets == ["Isolation is a risk", "42% agree"]


def test_intro_sentence_is_not_a_bullet():
    intro, column, plain, cover = _parse_slides(
        "# A\nWhy it matters.\n- Cost: lower\n- Time: shorter\n---\n"
        "# B\n### Travel time\n- Train: 2 hours\n- Plane: 3 hours\n---\n"
        "# C\nFirst line\nSecond line\n---\n# D\nOnly line"
    )
    assert (intro.lead, len(intro.bullets)) == ("Why it matters.", 2)
    # A single column has nothing beside it, so it becomes a normal list.
    assert (column.lead, column.columns) == ("Travel time", [])
    assert column.bullets == ["Train: 2 hours", "Plane: 3 hours"]
    assert (plain.lead, plain.bullets) == ("", ["First line", "Second line"])
    assert (cover.lead, cover.bullets) == ("", ["Only line"])


def test_paragraphs_become_a_list_except_on_the_cover():
    text = "Dr. Lee led the study in 2024. It took a year! Was it worth it?"
    cover, slide, single = _parse_slides(f"# A\n{text}\n---\n# B\n{text}\n---\n# C\n- One.")
    assert cover.bullets == [text]
    assert slide.bullets == [
        "Dr. Lee led the study in 2024.", "It took a year!", "Was it worth it?"
    ]
    assert single.bullets == ["One."]


def test_long_words_are_never_split():
    size = pptx_render._fit(["Evapotranspiration basics"], 3.5, 4.5, (36, 30, 24, 18), bold=True)
    assert pptx_render._text_width("Evapotranspiration", size, True) <= 3.5
    url = "https://example.org/" + "a" * 200
    assert pptx_render._fit([url], 3.5, 9, (20, 10)) == 20


@pytest.mark.parametrize("theme", list(pptx_gen.BUILTIN_THEMES))
@pytest.mark.parametrize(
    "body, expected",
    [
        ("An intro line\n- Plain one\n- Plain two", ["An intro line", "Plain two"]),
        ("An intro line\n- Cost: less\n- Time: none", ["An intro line", "Cost", "None"]),
        ("An intro line\n- **42%** renew", ["An intro line", "42%"]),
        ("An intro line\n| H1 | H2 |\n|---|---|\n| c1 | c2 |", ["An intro line", "c2"]),
        ("- Plain one\n- Plain two", ["Plain one", "Plain two"]),
        ("- Cost: lower rent\n- Time: no commute", ["Cost", "Lower rent", "No commute"]),
        ("- **42%** renew\n- **3x** faster", ["42%", "renew", "3x"]),
        ("### Left\n- a1\n### Right\n- b1", ["Left", "a1", "Right", "b1"]),
        ("| H1 | H2 |\n|---|---|\n| c1 | c2 |\n| only |", ["H1", "c2", "only"]),
        ("- Intro\n```\nx = 1\n```", ["Intro", "x = 1"]),
        (
            "- Intro\n### Left\n- a1\n### Right\n- b1\n"
            "| H1 | H2 |\n|---|---|\n| c1 | c2 |\n```\nx = 1\n```",
            ["Intro", "a1", "b1", "c1", "x = 1"],
        ),
    ],
)
def test_every_layout_keeps_all_text_inside_the_slide(tmp_path, theme, body, expected):
    deck = draw(tmp_path, f"{COVER}# The title\n{body}\n---\n# Last\n- z", theme)
    slide = deck.slides[1]
    content = texts(slide)
    for text in ["The title", *expected]:
        assert text in content
    for shape in slide.shapes:
        assert shape.left >= 0 and shape.top >= 0
        assert shape.left + shape.width <= deck.slide_width + 10
        assert shape.top + shape.height <= deck.slide_height + 10


def test_long_content_is_sized_to_its_area():
    texts_ = ["A sentence that is a good deal longer than it should be. " * 2] * 6
    size = pptx_render._fit(texts_, 11, 4.6, (26, 20, 16, 14, 12, 11, 10), gap=0.75)
    assert pptx_render._text_height(texts_, size, 11, gap=0.75) <= 4.6


def test_cover_shows_the_subtitle_and_never_the_notes(tmp_path):
    deck = draw(tmp_path, "# Deck\nA short subtitle\n> Welcome everyone.\n---\n# B\n- b")
    cover = texts(deck.slides[0])
    assert "A short subtitle" in cover
    assert "Welcome" not in cover
    assert "Welcome everyone." in deck.slides[0].notes_slide.notes_text_frame.text


def test_takeaways_before_sources_use_the_closing_design(tmp_path):
    deck = draw(
        tmp_path,
        COVER + "# A\n- a\n---\n# Key takeaways\n- One\n---\n"
        "# Sources\n- Survey https://example.org/a?b=1.\n- guide.pdf, page 2",
    )
    takeaways, sources = deck.slides[2], deck.slides[3]
    cover = pptx_gen.BUILTIN_THEMES["corporate"].cover
    assert takeaways.background.fill.fore_color.rgb == cover
    links = [
        run.hyperlink.address
        for shape in sources.shapes
        if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        for run in paragraph.runs
    ]
    assert "https://example.org/a?b=1" in links


def test_text_is_readable_in_every_theme():
    dark = dataclasses.replace(
        pptx_gen.BUILTIN_THEMES["corporate"],
        bg=pptx_gen._hex("101010"),
        title=pptx_gen._hex("FFFFFF"),
        body=pptx_gen._hex("CCCCCC"),
        muted=pptx_gen._hex("999999"),
        accent=pptx_gen._hex("222288"),
        dark=True,
        cover=None,
    )
    for theme in (*pptx_gen.BUILTIN_THEMES.values(), dark):
        for shown in (theme, theme.inverted()):
            for color in (shown.title, shown.body, shown.muted):
                assert pptx_render._contrast(color, shown.bg) >= 4.5, theme.name
            for background in (shown.bg, shown.surface()):
                accent = shown.accent_text(background)
                assert pptx_render._contrast(accent, background) >= 4.5, theme.name


def test_file_theme_matches_the_deck(tmp_path):
    draw(tmp_path, COVER + "# A\n- a", "elegant")
    theme = pptx_gen._theme_from_template(tmp_path / "deck.pptx")
    elegant = pptx_gen.BUILTIN_THEMES["elegant"]
    assert (theme.accent, theme.bg) == (elegant.accent, elegant.bg)
    assert theme.title_font == "Georgia"


def test_prompt_example_uses_the_documented_layouts(tmp_path):
    example = get_prompt("pptx_system").split("EXAMPLE:")[1].split("Do NOT include")[0]
    slides = _parse_slides(example)
    assert slides[0].bullets == ["What it costs, what it saves, and where to start"]
    assert all(pptx_render._labelled(text) for text in slides[2].bullets)
    assert len(slides[3].columns) == 2
    deck = draw(tmp_path, example)
    assert len(deck.slides) == len(slides)
    assert deck.slide_width == Inches(13.333) or deck.slide_width == 12192000


def test_builtin_templates_are_complete():
    themes = pptx_gen.BUILTIN_THEMES
    assert set(pptx_render._BUILTIN_DESCRIPTIONS) == set(themes)
    assert set(pptx_render.BUILTIN_TAGS) == set(themes)
    assert all(pptx_gen.builtin_preview(slug) for slug in themes)


def test_an_uploaded_template_keeps_its_look_over_a_builtin(tmp_path, monkeypatch):
    monkeypatch.setattr(pptx_gen, "get_custom_templates_dir", lambda: tmp_path)
    assert pptx_gen._resolve_theme("midnight")[1].decor == "rings"
    Presentation().save(str(tmp_path / "midnight.pptx"))
    assert not pptx_gen.is_builtin_template("midnight")
    assert pptx_gen._resolve_theme("midnight")[1].decor != "rings"


def test_a_long_opening_paragraph_becomes_a_list():
    sentence = "Coffee is one of the most popular drinks in the whole world today."
    long = pptx_gen._parse_slides("# Coffee\n" + " ".join([sentence] * 6))[0]
    assert long.bullets == [sentence] * 6
    # A short text is the subtitle of the cover, and stays whole.
    short = pptx_gen._parse_slides("# Coffee\n" + " ".join([sentence] * 2))[0]
    assert short.bullets == [f"{sentence} {sentence}"]


def test_card_text_is_not_tiny_next_to_its_heading(tmp_path):
    text = "This place soon became a public space where people met, read and shared their thoughts freely."
    source = "# Coffee\nHistory\n---\n# Cafés\n" + "\n".join(
        f"- {label}: {text}" for label in ("Meeting", "Reading", "Debate", "Freedom")
    )
    output = tmp_path / "cards.pptx"
    pptx_gen._render_deck(
        pptx_gen._parse_slides(source), pptx_gen.BUILTIN_THEMES["corporate"], "Coffee", output
    )
    sizes = {
        run.text: run.font.size.pt
        for shape in Presentation(output).slides[1].shapes
        if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        for run in paragraph.runs
    }
    assert sizes[text] >= 14
    assert sizes["Meeting"] <= 1.4 * sizes[text]


@pytest.mark.parametrize(
    "text, count",
    [
        ("Elle s'appela le « béèl ». Les Arabes la buvaient.", 2),
        ("They called it “coffee.” Everyone drank it.", 2),
        ("It spread quickly (by sea). Ports grew.", 2),
        ("هل تحب القهوة؟ الجميع يشربها.", 2),
        ("We met Dr. Lee in the café.", 1),
        ("The “U.S.” Navy drank it.", 1),
    ],
)
def test_sentences_of_a_paragraph(text, count):
    slide = pptx_gen._parse_slides(f"# Deck\nIntro\n---\n# Coffee\n{text}")[1]
    assert len(slide.bullets) == count


ARABIC = (
    "# الطاقة الشمسية\nدليل عملي\n---\n"
    "# لماذا الطاقة الشمسية؟\n- الشمس متوفرة\n- API سريع\n- الصيانة بسيطة\n---\n"
    "# مقارنة\n| النظام | السعر |\n|---|---|\n| متصل بالشبكة المحلية | 45000 |\n---\n"
    "# مثال\n- نحسب الإنتاج\n```python\nprint(3)\n```\n---\n# الخلاصة\n- ابدأ الآن\n- قارن العروض"
)


@pytest.mark.parametrize("theme", sorted(pptx_gen.BUILTIN_THEMES))
def test_arabic_decks_read_from_the_right(tmp_path, theme):
    deck = draw(tmp_path, ARABIC, theme)
    found = {}
    for number, slide in enumerate(deck.slides):
        for shape in slide.shapes:
            assert shape.left + shape.width > 0 and shape.left < deck.slide_width
            for paragraph in shape.text_frame.paragraphs if shape.has_text_frame else []:
                found[number, paragraph.text] = (shape, paragraph)
    title, paragraph = found[1, "لماذا الطاقة الشمسية؟"]
    bullets, _ = found[1, "الشمس متوفرة"]
    assert title.left > bullets.left + bullets.width
    for text in ("الشمس متوفرة", "API سريع"):
        properties = found[1, text][1]._p.pPr
        assert (properties.get("rtl"), properties.get("algn")) == ("1", "r")
    # Page numbers and code keep their order.
    page = found[1, "2 / 5"][1]._p.pPr
    assert (page.get("rtl"), page.get("algn")) == (None, "l")
    code = found[3, "print(3)"][1]._p.pPr
    assert (code.get("rtl"), code.get("algn")) == (None, "l")
    table = next(shape.table for shape in deck.slides[2].shapes if shape.has_table)
    assert [cell.text for cell in table.rows[0].cells] == ["السعر", "النظام"]
    assert table.columns[1].width > table.columns[0].width
    assert table.cell(1, 0).text_frame.paragraphs[0]._p.pPr.get("algn") == "r"


def test_a_deck_with_a_few_arabic_words_stays_left_to_right(tmp_path):
    deck = draw(tmp_path, COVER + "# Greetings\n- مرحبا means hello\n- شكرا means thank you")
    properties = [
        paragraph._p.pPr
        for shape in deck.slides[1].shapes
        if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
    ]
    assert all(item is None or item.get("rtl") is None for item in properties)


def test_arabic_text_is_measured_wide_enough():
    # Widths in Arial, relative to the font size.
    for text, width in (("سنة", 1.62), ("شبكة الكهرباء", 6.08)):
        assert width <= pptx_render._text_width(text, 72) <= 1.6 * width
    assert pptx_render._text_width("سَنَة", 72) == pptx_render._text_width("سنة", 72)


def test_sub_points_keep_their_level():
    slide, tabs, columns = _parse_slides(
        "# A\n- One\n  - Two\n    - Three\n      - Four\n  - Five\n- Six\n---\n"
        "# B\n1. One\n\t- Two\n   - Three\n2. Four\n   more\n---\n"
        "# C\n### Left\n  - a\n    - b\n### Right\n- c"
    )
    assert slide.bullets == ["One", "Two", "Three", "Four", "Five", "Six"]
    assert [point_level(text) for text in slide.bullets] == [0, 1, 2, 2, 1, 0]
    assert [point_level(text) for text in tabs.bullets] == [0, 1, 1, 0, 1]
    assert [[point_level(text) for text in texts] for _, texts in columns.columns] == [[0, 1], [0]]


NESTED = "- Cost: rent\n  - Office\n  - **42%** energy\n- Time: none\n  - No commute"


@pytest.mark.parametrize("theme", list(pptx_gen.BUILTIN_THEMES))
@pytest.mark.parametrize(
    "body",
    [
        NESTED,
        f"An intro line\n{NESTED}\n- Third\n- Fourth",
        f"### Left\n{NESTED}\n### Right\n- b1",
        f"{NESTED}\n| H1 | H2 |\n|---|---|\n| c1 | c2 |",
    ],
)
def test_sub_points_are_drawn_below_their_point(tmp_path, theme, body):
    for title in ("The title", "Key takeaways"):
        deck = draw(tmp_path, f"{COVER}# Other\n- z\n---\n# {title}\n{body}", theme)
        found = {
            paragraph.text: paragraph
            for shape in deck.slides[2].shapes
            if shape.has_text_frame
            for paragraph in shape.text_frame.paragraphs
        }
        main, sub = found["Cost: rent"], found["Office"]
        assert (main.level, sub.level, found["42% energy"].level) == (0, 1, 1)
        assert int(sub._p.pPr.get("marL")) > int(main._p.pPr.get("marL"))
        assert sub.runs[0].font.size < main.runs[0].font.size


def test_many_sub_points_fit_the_slide():
    points = _parse_slides("# A\n" + f"- Main\n{'  - ' + 'long words ' * 8}\n" * 9)[0].bullets
    sizes = (26, 20, 16, 12, 10)
    size = pptx_render._fit(points, 11.2, 4.6, sizes, gap=0.75)
    assert pptx_render._text_height(points, size, 11.2, gap=0.75) <= 4.6
    # The indent leaves less room for the text.
    assert pptx_render._point_width(points[1], size, 11.2) < 11.2


def test_long_lists_and_tables_continue_beside_themselves(tmp_path):
    items = "".join(f"- Item number {n}\n  - Detail\n" for n in range(12))
    rows = "".join(f"| Row {n} | {n} |\n" for n in range(30))
    deck = draw(
        tmp_path, f"{COVER}# List\n{items}---\n# Table\n| Name | Value |\n|---|---|\n{rows}"
    )
    boxes = [
        shape for shape in deck.slides[1].shapes if "Item number" in shape.text_frame.text
    ]
    assert len(boxes) == 2 and boxes[0].left + boxes[0].width <= boxes[1].left
    lines = [p.text for box in boxes for p in box.text_frame.paragraphs]
    assert lines[::2] == [f"Item number {n}" for n in range(12)]
    # A sub-point is never the first line of a column.
    assert boxes[1].text_frame.paragraphs[0].level == 0

    tables = [shape for shape in deck.slides[2].shapes if shape.has_table]
    cells = [[row.cells[0].text for row in shape.table.rows] for shape in tables]
    assert [column[0] for column in cells] == ["Name", "Name"]
    assert [*cells[0][1:], *cells[1][1:]] == [f"Row {n}" for n in range(30)]
    for shape in tables:
        assert shape.top + sum(row.height for row in shape.table.rows) <= Inches(6.95)


def test_footnotes_are_raised_and_shown_on_their_slide(tmp_path):
    markdown = (
        f"{COVER}# Costs\n- Seats cost 5 euros[^1][^b]\n- Second `[^1]`\n\n"
        "[^1]: Company reports.\n[^b]: Our **own**\n    estimate.\n---\n"
        "# Growth\n- Up[^late]\n- Not a note[^9]\n---\n# Thank you\n\n[^late]: Written last.\n"
    )
    _, costs, growth, end = _parse_slides(markdown)
    assert costs.bullets == ["Seats cost 5 euros¹, ²", "Second [^1]"]
    assert costs.footnotes == ["¹ Company reports.", "² Our own estimate."]
    assert growth.bullets == ["Up³", "Not a note[^9]"]
    assert growth.footnotes == ["³ Written last."]
    assert not end.has_content and not end.footnotes

    deck = draw(tmp_path, markdown)
    assert "¹ Company reports.   ² Our own estimate." in texts(deck.slides[1])
    assert "³ Written last." in texts(deck.slides[2])


def test_footnotes_without_a_slide_of_their_own_stay_visible(tmp_path):
    sources = _parse_slides("# A\n- Up[^1]\n---\n# Sources\n[^1]: Reports\n[^2]: Unused")
    assert sources[0].footnotes == [] and sources[1].bullets == ["[1] Reports", "[2] Unused"]
    (alone,) = _parse_slides("# A\n- Up\n\n[^1]: Nothing points here")
    assert alone.footnotes == ["¹ Nothing points here"]
    # Too long for the small line: whole in the speaker notes.
    long = "many words " * 60
    deck = draw(tmp_path, f"{COVER}# A\n- Up[^1]\n\n> Say this\n\n[^1]: {long}")
    notes = deck.slides[1].notes_slide.notes_text_frame.text
    assert notes.startswith("Say this") and long.strip() in notes
    assert "…" in texts(deck.slides[1])


@pytest.mark.parametrize("formula", ["$$x_i = 100$$", "$$\nx_i\n= 100\n$$", "\\[\nx_i = 100\n\\]"])
def test_formulas_on_their_own_lines_are_text(formula):
    (slide,) = _parse_slides(f"# A\n- One\n\n{formula}\n\n- Two")
    assert slide.bullets == ["One", "xᵢ = 100", "Two"]
    (code,) = _parse_slides(f"# A\n```\n{formula}\n[^1]: x\n```")
    assert code.code == [f"{formula}\n[^1]: x"]


def test_lists_and_tables_too_long_for_a_slide_go_on_to_the_next(tmp_path):
    items = "".join(f"- Point number {n} with some words\n" for n in range(41))
    rows = "".join(f"| Row {n} | {n} |\n" for n in range(41))
    deck = draw(
        tmp_path,
        f"{COVER}# List\nIntro.\n{items}\n> Say this\n---\n"
        f"# Table\n| Name | Value |\n|---|---|\n{rows}",
    )
    slides = list(deck.slides)
    assert [texts(slide).split("\n")[0] for slide in slides[1:]] == ["List"] * 2 + ["Table"] * 2
    shown = "\n".join(texts(slide) for slide in slides).split("\n")
    assert [line for line in shown if line.startswith("Point")] == [
        f"Point number {n} with some words" for n in range(41)
    ]
    assert [line for line in shown if line.startswith("Row")] == [f"Row {n}" for n in range(41)]
    assert [slide.has_notes_slide for slide in slides[1:3]] == [True, False]
    for slide in slides[3:]:
        for table in (shape for shape in slide.shapes if shape.has_table):
            assert table.table.cell(0, 0).text == "Name"
            assert table.top + sum(row.height for row in table.table.rows) <= Inches(6.6)


def test_a_list_that_fits_stays_on_one_slide(tmp_path):
    items = "".join(f"- Point {n}\n" for n in range(24))
    assert len(draw(tmp_path, f"{COVER}# List\n{items}").slides) == 2

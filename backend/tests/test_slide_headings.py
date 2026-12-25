"""Slides with several headings keep all of them."""

import pytest

from app.services.artifacts.pptx_gen import _split_deck
from app.services.artifacts.pptx_slides import _parse_slide


def test_a_second_level_heading_under_the_title_is_its_subtitle():
    slide = _parse_slide("# Electric vans\n\n## What they cost\n\n- Rent\n- Power")
    assert (slide.title, slide.lead, slide.bullets) == (
        "Electric vans",
        "What they cost",
        ["Rent", "Power"],
    )
    assert not slide.is_section


def test_several_headings_under_the_title_are_columns():
    slide = _parse_slide("# Vans\n\n## Diesel\n- Cheap\n\n## Electric\n- Quiet")
    assert slide.title == "Vans"
    assert slide.columns == [("Diesel", ["Cheap"]), ("Electric", ["Quiet"])]


@pytest.mark.parametrize("first", ["An opening line", "## A section"])
def test_the_text_before_the_title_is_kept(first):
    slide = _parse_slide(f"{first}\n\n# Title\n\n- a\n- b")
    assert (slide.title, slide.lead) == ("Title", first.removeprefix("## "))
    assert not slide.is_section


@pytest.mark.parametrize("mark", ["# ", "## "])
def test_slides_without_a_divider_between_them_are_separated(mark):
    parts = _split_deck(f"# Deck\nIntro\n\n---\n\n{mark}One\n\n- a\n\n{mark}Two\n\n- b")
    assert [_parse_slide(part).title for part in parts] == ["Deck", "One", "Two"]


def test_one_slide_is_not_separated():
    for deck in (
        "# Vans\n\n## Diesel\n- Cheap\n\n## Electric\n- Quiet",
        "# Setup\n\n- Run it\n\n```bash\n# first\nls\n# second\nls\n```",
        "# Setup\n\n- Run it\n\n~~~\n# first\nls\n~~~",
        "## Part one\n# Costs\n\n- a",
    ):
        assert len(_split_deck(deck)) == 1


def test_lines_across_the_slide_are_not_text():
    slide = _parse_slide("# A\n\n- x\n\n***\n\n- **y**\n\n___")
    assert slide.bullets == ["x", "y"]


def test_code_between_tildes_is_code():
    slide = _parse_slide("# A\n\n~~~python\n# note\nx = 1\n~~~")
    assert (slide.title, slide.code) == ("A", ["# note\nx = 1"])

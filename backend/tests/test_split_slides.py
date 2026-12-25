"""Splitting a deck into slides leaves the dividers of code blocks alone."""

import pytest

from app.services.artifacts.pptx_gen import _split_deck
from app.services.artifacts.pptx_slides import _parse_slides, split_slides


def _titles(markdown: str) -> list[str]:
    return [slide.title for slide in _parse_slides(markdown)]


def test_dividers_separate_slides():
    parts = split_slides("# A\n\n---\n\n# B\n  ---  \n# C\n----\n- x")
    assert [part.strip() for part in parts] == ["# A", "# B", "# C\n----\n- x"]


@pytest.mark.parametrize("fence", ["```yaml", "```"])
def test_a_divider_inside_code_belongs_to_the_code(fence):
    deck = f"# Cover\n---\n# Config\n{fence}\nname: a\n---\nname: b\n```\n---\n# End\n- done"
    slides = _parse_slides(deck)
    assert [slide.title for slide in slides] == ["Cover", "Config", "End"]
    assert slides[1].code == ["name: a\n---\nname: b"]
    assert len(_split_deck(deck)) == 3


@pytest.mark.parametrize(
    "deck",
    [
        # Never closed.
        "# A\n```python\nx = 1\n---\n# B\n- b\n---\n# C\n- c",
        # Never closed, then a proper block.
        "# A\n```python\nx = 1\n---\n# B\n```python\ny = 2\n```\n---\n# C\n- c",
        # Opened and closed on one line.
        "# A\n```x = 1```\n---\n# B\n- b\n---\n# C\n```\ny\n```",
    ],
)
def test_a_broken_code_block_does_not_swallow_slides(deck):
    assert len(split_slides(deck)) == 3
    assert _titles(deck)[0] == "A"


@pytest.mark.parametrize("fence", ["```markdown", "```md", "```"])
def test_a_whole_deck_in_a_code_block_is_still_a_deck(fence):
    deck = f"Here it is:\n{fence}\n# A\n- a\n---\n# B\n- b\n```"
    assert len(split_slides(deck)) == 2


def test_comments_in_an_example_do_not_split_its_slide():
    example = "```\n# first file\na: 1\n---\n# second file\nb: 2\n```"
    deck = f"# Cover\n---\n# Settings\n{example}\n---\n# End\n- x"
    slides = _parse_slides(deck)
    assert [slide.title for slide in slides] == ["Cover", "Settings", "End"]
    assert slides[1].code == ["# first file\na: 1\n---\n# second file\nb: 2"]


def test_slides_in_a_block_after_the_cover_stay_slides():
    deck = "# Cover\n---\n```\n# One\n- a\n---\n# Two\n- b\n```"
    assert len(split_slides(deck)) == 3

"""Slide text keeps what the user or the model wrote, without raw Markdown."""

import pytest

from app.services.artifacts.pptx_slides import _parse_slides, _plain


@pytest.mark.parametrize(
    "markdown,text",
    [
        ("5 * 3 * 2 = 30", "5 * 3 * 2 = 30"),
        ("2 ** 3", "2 ** 3"),
        (r"\*Without\* tax", "*Without* tax"),
        ("***both*** ~~old~~", "both old"),
        ("**unclosed", "unclosed"),
        ("a<br>b <b>c</b>", "a b c"),
        ("R&amp;D and Q&A", "R&D and Q&A"),
        ("snake_case __init__ `x_y * 2`", "snake_case __init__ x_y * 2"),
        ("[**The** page](https://a.com/b_c)", "The page (https://a.com/b_c)"),
        ("Price < 5 and > 3", "Price < 5 and > 3"),
        ("نمو **بنسبة** 12%", "نمو بنسبة 12%"),
        ("", ""),
    ],
)
def test_inline_text(markdown, text):
    assert _plain(markdown) == text


def test_every_list_marker_is_removed():
    (slide,) = _parse_slides("# T\n- A\n* B\n+ C\n1. D\n2) E\n- [ ] F\n- [x] G\n- 2026 H")
    assert slide.bullets == ["A", "B", "C", "D", "E", "F", "G", "2026 H"]


def test_speaker_notes_have_no_markdown():
    (slide,) = _parse_slides("# T\n- A\n> Mention the **12%** rise\n> and 2 * 3")
    assert slide.notes == "Mention the 12% rise\nand 2 * 3"

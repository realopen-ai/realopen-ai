"""Text prepared for reading aloud keeps its meaning."""

import time

import pytest

from app.services.artifacts.report_gen import _parse_title
from app.voice.tts.chunker import SentenceChunker, clean_for_tts


@pytest.mark.parametrize(
    "markdown,spoken",
    [
        ("5 * 3 * 2 = 30", "5 * 3 * 2 = 30"),
        ("snake_case_name and _this_ or __that__", "snake_case_name and this or that"),
        ("**Bold**, *it* and ***both***", "Bold, it and both"),
        ("## Title\n\n- one\n- two!\n- three\n\nDone", "Title. one. two! three. Done"),
        ("| City | Sales |\n|---|--:|\n| Fes | 9 |\n", "City, Sales. Fes, 9."),
        ("A sentence\nover two lines", "A sentence over two lines"),
        ("**النتيجة** جيدة", "النتيجة جيدة"),
    ],
)
def test_clean_for_tts(markdown, spoken):
    assert clean_for_tts(markdown) == spoken


def test_an_arabic_question_ends_a_sentence():
    chunker = SentenceChunker(min_chars=5, max_chars=200, flush_ms=100000)
    assert chunker.feed("كيف حالك اليوم؟ أنا بخير") == ["كيف حالك اليوم؟"]


@pytest.mark.parametrize(
    "heading,title",
    [
        ("# Using snake_case_name", "Using snake_case_name"),
        ("# Why 5 * 3 * 2 **matters**", "Why 5 * 3 * 2 matters"),
        ("# R&amp;D of [Acme](https://example.com)", "R&D of Acme"),
    ],
)
def test_report_titles_keep_their_text(heading, title):
    assert _parse_title(f"{heading}\n\nText")[0] == title


@pytest.mark.parametrize(
    "unit", ["![\\", "![](", "[\\", "[](", "[^", "\t", " ", "|\t", "__a", "**a", "*a", "~~", "> "]
)
def test_cleaning_stays_fast_on_repeated_marks(unit):
    text = "x\n" + unit * (100_000 // len(unit)) + "\ny"
    started = time.perf_counter()
    clean_for_tts(text)
    # Scanning again from every mark took a minute or more here.
    assert time.perf_counter() - started < 5


def test_quoted_lists_links_with_parentheses_and_images_after_titles():
    text = "# Paris ![logo](a.png)\n> - [City](https://x.org/Paris_(city))\n> - **Big**\n"
    assert clean_for_tts(text) == "Paris. City. Big."

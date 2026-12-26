"""A sentence cut by the end of a page is whole in the passage where it begins."""

import pytest

from app.services.retrieval.rag import ExtractedPage, chunk_pages

FIRST = "The lease can be ended by either side with a notice"
REST = "period of three months. The deposit is paid back later."


def _chunks(*texts):
    return chunk_pages([ExtractedPage(number, text) for number, text in enumerate(texts, 1)])


def test_the_rest_of_the_sentence_is_added():
    first, second = _chunks(FIRST, REST)
    assert first.text == f"{FIRST} period of three months."
    assert first.page_number == 1
    assert second.text == REST  # the next page stays as it is


def test_repeated_headers_and_footers_are_skipped():
    pages = [f"The lease\n{text}\nPage {n} of 3" for n, text in enumerate((FIRST, REST, "End."), 1)]
    assert "with a notice period of three months." in _chunks(*pages)[0].text


def test_only_the_last_passage_changes():
    long = "This sentence stands alone on its page. " * 80 + FIRST
    *others, last, following = _chunks(long, REST)
    assert last.text.endswith("with a notice period of three months.")
    assert not any("three months" in chunk.text for chunk in others)


@pytest.mark.parametrize(
    "first,second",
    [
        (FIRST + ".", REST),  # finished
        (FIRST, "The deposit is paid back later."),  # another sentence
        ("Chapter two", REST),  # a title
        (FIRST, "period of " + "many " * 100 + "months."),  # too long
        ("| a | b |\n| --- | --- |\n| one of many long cells | two |", REST),
        (FIRST, ""),
    ],
)
def test_other_pages_stay_as_they_are(first, second):
    assert [chunk.text for chunk in _chunks(first, second) if chunk.page_number == 1] == [first]

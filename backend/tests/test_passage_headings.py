"""A passage from the middle of a section says which section it is from."""

from app.services.retrieval.chunking import split_page

FILLER = "The parties keep the place clean and report every damage in writing. " * 4


def _passages(text, size=300):
    return split_page(text, size, 40)


def test_passages_inside_a_section_begin_with_its_headings():
    text = f"# Handbook\n\n## Garage\n\n{FILLER}The notice period is two months.\n\n## Shop\n\n{FILLER}"
    found = next(p for p in _passages(text) if "two months" in p.text)
    assert found.text.startswith("[Handbook > Garage]\n")
    assert all("Shop" in p.text for p in _passages(text)[-1:])
    assert "Garage" not in _passages(text)[-1].text


def test_a_passage_with_its_own_heading_gets_only_those_above():
    text = f"# Handbook\n\n{FILLER}\n\n## A > B\n\n{FILLER * 3}"
    first, *rest = _passages(text)
    assert first.text.startswith("# Handbook")
    own = [p.text for p in rest if p.text.startswith("[Handbook]\n## A > B")]
    assert len(own) == 1
    assert any("[Handbook > A > B]" in p.text for p in rest)


def test_a_later_section_closes_the_deeper_ones():
    text = f"# One\n\n### Deep\n\n{FILLER}\n\n# Two\n\n{FILLER * 3}"
    assert _passages(text)[-1].text.startswith("[Two]\n")


def test_line_numbers_stay_those_of_the_document():
    text = f"# Handbook\n\n{FILLER}\n\nThe last line is here."
    last = _passages(text)[-1]
    assert last.line_end == text.count("\n") + 1


def test_comments_in_code_and_sheet_names_are_no_headings():
    code = "```\n# not a heading\n" + "run this command again\n" * 40 + "```\n"
    assert not any("[not a heading]" in p.text for p in _passages(code))
    sheet = "# Sheet: Costs\n" + "one line of words\n" * 60
    assert not any(p.text.startswith("[") for p in _passages(sheet))


def test_very_long_headings_and_plain_text_are_left_alone():
    assert not any(p.text.startswith("[") for p in _passages(f"# {'long ' * 60}\n\n{FILLER * 2}"))
    assert not any(p.text.startswith("[") for p in _passages(FILLER * 5))

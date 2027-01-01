"""Lines with both Arabic and Latin words are read in the order they were written."""

import pytest

from app.services.documents.mixed_lines import LTR, RTL, in_written_order
from app.services.documents.pdf_text import _Char, _order_mixed_lines


def _shown(text: str, start: float = 0, top: float = 0) -> list[_Char]:
    """The letters as they stand on the page, from left to right."""
    return [
        _Char(letter, (start + 10 * i, top, start + 10 * i + 9, top + 10))
        for i, letter in enumerate(text)
    ]


def _read(chars, base: str) -> str:
    return "".join(c.text for c in in_written_order(chars, base, LTR, lambda: _Char(" ")))


AHMED, BOOK, CITY = "أحمد", "كتاب", "مدينة"


@pytest.mark.parametrize("scrambled", [False, True])
@pytest.mark.parametrize(
    ("base", "shown", "written"),
    [
        (LTR, f"Le mot {BOOK[::-1]} ici", f"Le mot {BOOK} ici"),
        # Two words of the other language change places on the page.
        (LTR, f"Nom {BOOK[::-1]} {AHMED[::-1]} fin", f"Nom {AHMED} {BOOK} fin"),
        (RTL, f"{CITY[::-1]} Jean Dupont {AHMED[::-1]}", f"{AHMED} Jean Dupont {CITY}"),
        # Numbers run to the right in both.
        (RTL, f"TTC {CITY[::-1]} 1,250.50 {BOOK[::-1]}", f"{BOOK} 1,250.50 {CITY} TTC"),
        # Brackets are stored as they are drawn, or as they are meant.
        (RTL, f"(Code civil) {BOOK[::-1]}", f"{BOOK} (Code civil)"),
        (RTL, f")Code civil( {BOOK[::-1]}", f"{BOOK} (Code civil)"),
        (LTR, f"Nom ({BOOK[::-1]}( fin", f"Nom ({BOOK}) fin"),
        # A number drawn before the Arabic word it follows.
        (LTR, f"Total (300 ({BOOK[::-1]} DH", f"Total ({BOOK}) 300 DH"),
    ],
)
def test_the_order_comes_from_the_page(base, shown, written, scrambled):
    chars = _shown(shown)
    if scrambled:
        chars.reverse()
    assert _read(chars, base) == written


def test_letters_of_one_shape_and_vowel_marks_stay_together():
    box = (20, 0, 29, 10)
    chars = [
        _Char("A", (0, 0, 9, 10)),
        _Char("ل", box),
        _Char("ا", box),
        _Char("\u064e", (21, -3, 28, 0)),
    ]
    assert _read(chars, LTR).replace(" ", "") == "Aلا\u064e"


def test_arabic_cut_into_lines_beside_french_is_one_line():
    left, right = _shown("Maroc"), _shown(CITY[::-1], start=300)
    end = [_Char("\r"), _Char("\n")]
    chars = [*left, *end, *right[:2], *end, *right[2:], *end, *_shown("Rabat", top=30)]
    text = "".join(char.text for char in _order_mixed_lines(chars))
    assert text == f"Maroc {CITY}\r\nRabat"


def test_other_lines_are_not_touched():
    for lines in (
        [_shown("One"), _shown("Two", start=300)],
        [_shown(BOOK[::-1]), _shown(CITY[::-1], top=30)],
        [[_Char("A"), _Char("ب")]],  # letters without a place
    ):
        chars = [char for line in lines for char in [*line, _Char("\n")]]
        assert _order_mixed_lines(chars) == chars

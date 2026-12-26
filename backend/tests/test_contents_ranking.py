"""A table of contents does not take the place of the answer."""

import pytest

from app.services.retrieval.contents import is_contents

CONTENTS = "\n".join(
    f"{number}. {title}{gap}{page}"
    for number, (title, gap, page) in enumerate(
        [
            ("Introduction", "\t\t\t", 5),
            ("The heart and its arteries", " ........ ", 12),
            ("Cancer de l’estomac", " ", 28),
            ("Douleur abdominale", " · · · ", 28),
            ("أمراض القلب", "\t", 41),
            ("Index of terms", "  ", 1003),
        ],
        1,
    )
)


def test_a_table_of_contents_is_recognized():
    assert is_contents(CONTENTS)
    assert is_contents("CONTENTS\nPart one\n" + CONTENTS)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "The heart has four chambers.\n" * 10,
        "\n".join(CONTENTS.splitlines()[:4]),  # a short list
        "\n".join(
            f"Product {name}  {price}"
            for name, price in zip("abcdefgh", [90, 12, 40, 7, 88, 3, 51, 20])
        ),
        "\n".join(f"| Rent {year} | {year * 3} |" for year in range(2015, 2025)),
        CONTENTS + "\n" + "A sentence that says something about it.\n" * 6,
    ],
)
def test_other_texts_are_not(text):
    assert not is_contents(text)

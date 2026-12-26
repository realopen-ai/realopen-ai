"""Recognizes a table of contents: it names every topic, but answers nothing."""

import re

_ENTRY = re.compile(r"[^\W\d_]{2}.*?[\s.…·_]+(\d{1,4})$")
_FEWEST_ENTRIES = 6


def is_contents(text: str) -> bool:
    """True when most lines are a title followed by a page number that only goes up."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # The pattern is slow, and most lines of a text do not end with a number.
    ending = [line for line in lines if line[-1].isdigit()]
    if len(ending) < _FEWEST_ENTRIES or len(ending) < 0.6 * len(lines):
        return False
    pages = [int(found[1]) for line in ending if (found := _ENTRY.search(line))]
    if len(pages) < _FEWEST_ENTRIES or len(pages) < 0.6 * len(lines):
        return False
    steps = list(zip(pages, pages[1:]))
    # Numbers in a table of prices or results go up and down.
    return sum(after >= before for before, after in steps) >= 0.8 * len(steps)

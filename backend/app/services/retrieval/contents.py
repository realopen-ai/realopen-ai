"""Recognizes a table of contents: it names every topic, but answers nothing."""

import re

_ENTRY = re.compile(r"[^\W\d_]{2}.*?[\s.…·_]+(\d{1,4})$")
_FEWEST_ENTRIES = 6


def is_contents(text: str) -> bool:
    """True when most lines are a title followed by a page number that only goes up."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    pages = [int(found[1]) for line in lines if (found := _ENTRY.search(line))]
    if len(pages) < _FEWEST_ENTRIES or len(pages) < 0.6 * len(lines):
        return False
    steps = list(zip(pages, pages[1:]))
    # Numbers in a table of prices or results go up and down.
    return sum(after >= before for before, after in steps) >= 0.8 * len(steps)

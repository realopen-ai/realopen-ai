"""Tell two memories apart when their words are close but their facts are not.

A fact taken for a duplicate is lost, while a real duplicate that is kept does
little harm and is merged by the next memory audit. Doubts keep both.
"""

import re

_NUMBER = re.compile(r"\d+(?:[.,\u066b\u066c]\d+)*")
_NEGATION = re.compile(
    r"\b(?:not|no|never|without|cannot|ne|pas|jamais|aucune?|sans"
    r"|لا|ليس|ليست|لست|لم|لن|بدون)\b|n['’]t\b|\bn['’]"
)


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\D", "", number) for number in _NUMBER.findall(text)}


def _plain(text: str) -> str:
    """Lowercase, with one way of writing digits."""
    return re.sub(r"\d", lambda digit: str(int(digit[0])), text.lower())


def _one_word_replaced(new: str, old: str, fillers: frozenset) -> bool:
    """ "Works in a bank" and "works in a school", but not "a dog" and "the dog"."""
    first, second = (re.findall(r"\w+", text) for text in (new, old))
    if len(first) != len(second):
        return False
    changed = [pair for pair in zip(first, second, strict=True) if pair[0] != pair[1]]
    return len(changed) == 1 and not set(changed[0]) <= fillers


def states_another_fact(new: str, old: str, fillers: frozenset) -> bool:
    """Whether *new* says something that *old* does not, whatever their similarity."""
    new, old = _plain(new), _plain(old)
    return (
        not _numbers(new) <= _numbers(old)
        or bool(_NEGATION.search(new)) != bool(_NEGATION.search(old))
        or _one_word_replaced(new, old, fillers)
    )

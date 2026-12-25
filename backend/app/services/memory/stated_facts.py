"""Plain statements about the user, read without the language model.

Deliberately narrow: the model remains the main extractor, and a wrong fact
costs more than a missed one. A name or a place must be written like one.
"""

import re
from typing import Iterator, Tuple

_WORD = r"[^\W\d_][\w'’.\-]*"
_NAME = rf"{_WORD}(?: {_WORD}){{0,2}}"
# The rest of the sentence, which is not part of the name, place or liking.
_CLAUSE = re.compile(
    r"[,;:(!?\n]|\.(?:\s|$)|\s[-–—]\s"
    r"|\s(?:but|because|since|although|though|when|while|which|who|if|so|and (?:i|my|we)|please"
    r"|right now)\b",
    re.IGNORECASE,
)
_AFTER_NAME = re.compile(r"\s(?:and|or|from|with|for|in|on|at|is|not|now|again)\b.*", re.IGNORECASE)
_NOT_A_NAME = re.compile(
    r"(?:not|in|on|at|the|a|an|my|your|very|too|so|also|hard|wrong|here|there|missing|spelled"
    r"|misspelled|written|back|later|today|tonight|tomorrow|now|when|if|by|asap|crazy"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
    re.IGNORECASE,
)
_VAGUE = re.compile(
    r"(?:it|its|this|that|these|those|them|him|her|you|your|the|how|what|when|where|if|to see"
    r"|one|both|all of|none)\b",
    re.IGNORECASE,
)


def _cut(text: str) -> str:
    return _CLAUSE.split(text, maxsplit=1)[0].strip()


def _proper(text: str) -> bool:
    """Written like a name: a capital, or an alphabet without capitals."""
    return bool(text) and not text[0].islower()


def _name(text: str, *, capital: bool = True) -> str:
    name = _AFTER_NAME.sub("", _cut(text))
    match = re.match(_NAME, name)
    if not match or _NOT_A_NAME.match(name) or (capital and not _proper(name)):
        return ""
    return match[0]


def _find(pattern: str, text: str) -> str:
    match = re.search(rf"\b{pattern}\s+([^\n]{{2,120}})", text, re.IGNORECASE)
    return match[1] if match else ""


def stated_facts(text: str) -> Iterator[Tuple[str, str]]:
    """(fact, category) for what the user says plainly about themselves."""
    if name := _name(_find(r"my name is", text), capital=False):
        yield f"User's name is {name}.", "identity"
    if name := _name(_find(r"call me", text)):
        yield f"User wants to be called {name}.", "identity"
    for pattern, verb in ((r"i live in", "lives in"), (r"i(?: am|['’]m) from", "is from")):
        place = re.split(r"\sand\b", _cut(_find(pattern, text)))[0]
        if _proper(place):
            yield f"User {verb} {place}.", "identity"
    for pattern, verb in (
        (r"i (?:prefer|like|love)", "prefers"),
        (r"i (?:hate|dislike|(?:do not|don['’]t|really don['’]t) (?:like|love))", "dislikes"),
    ):
        thing = _cut(_find(pattern, text))
        if len(thing) >= 3 and not _VAGUE.match(thing):
            yield f"User {verb} {thing}.", "preference"
    relations = (
        "girlfriend|boyfriend|wife|husband|partner|sister|brother|mother|mom|father|dad|son"
        "|daughter|friend|colleague|boss"
    )
    match = re.search(rf"\bmy ({relations})(?: is|['’]s)\s+([^\n]{{2,80}})", text, re.IGNORECASE)
    if match and (name := _name(match[2])):
        yield f"User's {match[1].lower()} is {name}.", "fact"
    wish = r"i (?:(?:want|would like|plan|hope) to|wanna) "
    for pattern, verb in (
        (wish + r"(?:(?:go|travel) to|visit)", "visit"),
        (wish + r"move to", "move to"),
    ):
        place = _cut(_find(pattern, text))
        if _proper(place):
            yield f"User wants to {verb} {place}.", "goal"

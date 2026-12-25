"""Footnotes in a report: "text[^1]" with "[^1]: source" anywhere below it.

The PDF and the Word file show a small number in the text and the numbered notes
together, under their own heading when the report has one, otherwise at the end.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token

NOTE_LINK = "#footnote-"
_MARK_RE = re.compile(r"\[\^([^\]\s]+)\]")
_NOTE_RE = re.compile(r"\[\^([^\]\s]+)\]:[ \t]*(.*)")
_EMPTY_BLOCKS = ("list_item", "bullet_list", "ordered_list", "blockquote")


def without_note_marks(text: str, source: str) -> str:
    """*text* without the marks of footnotes that *source* defines."""
    return _MARK_RE.sub(lambda mark: "" if f"{mark[0]}:" in source else mark[0], text)


def _note_rule(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    after_note = bool(state.tokens) and state.tokens[-1].type == "note_close"
    if state.env.get("in_note") or state.is_code_block(start) and not after_note:
        return False
    first = state.src[state.bMarks[start] + state.tShift[start] : state.eMarks[start]]
    note = _NOTE_RE.match(first)
    if not note:
        return False

    def is_indented(line: int) -> bool:
        return state.sCount[line] - state.blkIndent >= 2

    def starts_note(line: int) -> bool:
        return bool(_NOTE_RE.match(state.src, state.bMarks[line] + state.tShift[line]))

    following = start + 1 < end and not state.isEmpty(start + 1) and is_indented(start + 1)
    if not note[2].strip() and not following:
        return False
    if silent:
        return True
    # A second mark in the note is text, not an address definition that is hidden.
    lines = ["\\" + note[2] if _NOTE_RE.match(note[2]) else note[2]]
    line = start + 1
    while line < end:
        if state.isEmpty(line):
            # A paragraph further in still belongs to the note.
            text = state.skipEmptyLines(line)
            if text >= end or not is_indented(text) or starts_note(text):
                break
            lines += [""] * (text - line)
            line = text
        elif (
            state.sCount[line] < state.blkIndent
            or starts_note(line)
            or (
                not is_indented(line)
                and any(
                    rule(state, line, end, True)
                    for rule in state.md.block.ruler.getRules("paragraph")
                )
            )
        ):
            break
        lines.append(state.getLines(line, line + 1, state.blkIndent + 4, False))
        line += 1

    state.env.setdefault("notes", set()).add(note[1])
    state.push("note_open", "", 1).meta = {"label": note[1]}
    inside = len(state.tokens)
    state.env["in_note"] = True
    state.md.block.parse("\n".join(lines), state.md, state.env, state.tokens)
    state.env["in_note"] = False
    for token in state.tokens[inside:]:
        token.map = None  # Its lines are not those of the report.
    state.push("note_close", "", -1)
    state.line = line
    return True


def _mark_rule(state: StateInline, silent: bool) -> bool:
    if not state.src.startswith("[^", state.pos):
        return False
    mark = _MARK_RE.match(state.src, state.pos)
    if not mark or mark[1] not in state.env.get("notes", ()):
        return False
    if not silent:
        state.push("note_mark", "", 0).meta = {"label": mark[1]}
    state.pos = mark.end()
    return True


def add_notes(parser: MarkdownIt) -> None:
    parser.block.ruler.before("code", "note", _note_rule, {"alt": ["paragraph"]})
    parser.inline.ruler.before("link", "note_mark", _mark_rule)


@dataclass
class _Note:
    label: str
    place: int  # among the other tokens of the report
    tokens: List[Token]
    number: int = 0

    @property
    def text(self) -> str:
        return "".join(token.content for token in self.tokens)


def _mark(number: int, after_mark: bool) -> List[Token]:
    text = f", {number}" if after_mark else str(number)
    return [
        Token("sup_open", "sup", 1),
        Token("link_open", "a", 1, attrs={"href": f"{NOTE_LINK}{number}"}),
        Token("text", "", 0, content=text, meta={"note": True}),
        Token("link_close", "a", -1),
        Token("sup_close", "sup", -1),
    ]


def arrange_notes(tokens: List[Token]) -> List[Token]:
    """Number the footnotes and put them together in one list."""
    notes: List[_Note] = []
    rest: List[Token] = []
    homes: List[int] = []  # places right under a heading where notes were written
    taken: Optional[int] = None  # where the last note was, when nothing followed it yet
    note: Optional[_Note] = None
    for token in tokens:
        if token.type == "note_open":
            note = _Note(token.meta["label"], len(rest), [])
            continue
        if token.type == "note_close":
            assert note
            if not any((other.label, other.text) == (note.label, note.text) for other in notes):
                notes.append(note)
            note, taken = None, len(rest)
        elif note:
            note.tokens.append(token)
            continue
        elif (
            taken == len(rest)
            and token.nesting < 0
            and token.type.removesuffix("_close") in _EMPTY_BLOCKS
            and rest[-1].type == token.type.replace("_close", "_open")
        ):
            rest.pop()  # A list that only held notes.
            taken = len(rest)
        else:
            rest.append(token)
            continue
        if rest and rest[-1].type == "heading_close":
            homes.append(len(rest))
    if not notes:
        return tokens

    by_label: Dict[str, List[_Note]] = {}
    for note in notes:
        by_label.setdefault(note.label, []).append(note)
    ordered: List[_Note] = []

    def number_marks(block: Token, place: int) -> None:
        children: List[Token] = []
        after_mark = False
        for child in block.children or []:
            if child.type != "note_mark":
                children.append(child)
                after_mark = False
                continue
            # Chapters may each start again at 1: take the next note with this name.
            same = by_label[child.meta["label"]]
            found = next((note for note in same if note.place >= place), same[-1])
            if not found.number:
                ordered.append(found)
                found.number = len(ordered)
            children += _mark(found.number, after_mark)
            after_mark = True
        block.children = children

    for place, token in enumerate(rest):
        if token.type == "inline":
            number_marks(token, place)
    done = 0
    while len(ordered) < len(notes) or done < len(ordered):
        if done == len(ordered):
            # Nothing in the text points to this one, but it is not lost.
            note = next(note for note in notes if not note.number)
            ordered.append(note)
            note.number = len(ordered)
        for token in ordered[done].tokens:
            if token.type == "inline":
                number_marks(token, ordered[done].place)
        done += 1

    listed = [Token("ordered_list_open", "ol", 1, block=True, attrs={"class": "notes"})]
    for note in ordered:
        paragraphs = [token for token in note.tokens if token.type.startswith("paragraph_")]
        for token in paragraphs:
            token.hidden = token.hidden or len(paragraphs) == 2
        item = {"id": f"{NOTE_LINK[1:]}{note.number}"}
        listed.append(Token("list_item_open", "li", 1, block=True, attrs=item))
        listed += note.tokens
        listed.append(Token("list_item_close", "li", -1, block=True))
    listed.append(Token("ordered_list_close", "ol", -1, block=True))

    for home in reversed(homes):
        if home == len(rest) or rest[home].type == "heading_open":
            return [*rest[:home], *listed, *rest[home:]]
    return [*rest, Token("hr", "hr", 0, block=True), *listed]

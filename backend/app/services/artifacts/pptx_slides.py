"""Slide Markdown: the format the model writes and the editor saves."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from app.services.artifacts.report_markdown import inline_text
from app.services.artifacts.report_math import script_text

# ── Text sanitization — the LLM-output repair killer ─────────────────
#
# XML 1.0 (which OOXML uses) only allows: #x9 | #xA | #xD | #x20-#xD7FF |
# #xE000-#xFFFD | #x10000-#x10FFFF.  LLM output occasionally contains
# control characters (vertical tab, form feed, C1 controls, lone
# surrogates …).  python-pptx happily serializes some of them, and
# PowerPoint then refuses the file → "repair" prompt.  We strip them all
# before any string reaches the XML layer.

# Characters that are XML-valid but render unpredictably in text boxes
# (zero-width joiners, bidi marks, line/paragraph separators, BOM, …).
_WEIRD_WS_RE = re.compile(
    "[\u200b\u200c\u200d\u200e\u200f\u2028\u2029\u202a-\u202f\u205f-\u206f\ufeff]"
)

# Everything not allowed in presentation text. Stricter than the raw XML
# Char production: we also drop #x7F-#x9F (DEL + C1 controls) and lone
# surrogates — they are XML-tolerated but hostile to OOXML parsers.
_XML_INVALID_RE = re.compile(
    "[^\t\n\r\x20-\x7e\u00a0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]"
)


def _sanitize_text(text: Optional[str]) -> str:
    """Return an XML-safe, presentation-safe version of *text*."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\t", " ")
    text = _WEIRD_WS_RE.sub(" ", text)
    text = _XML_INVALID_RE.sub("", text)
    # Collapse runs of spaces created by the substitutions above.
    text = re.sub(r" {3,}", "  ", text)
    return text.strip()


class SubPoint(str):
    """A bullet under another bullet, one or more levels down."""

    level: int

    def __new__(cls, text: str, level: int = 1):
        point = super().__new__(cls, text)
        point.level = level
        return point


def point_level(text: str) -> int:
    return getattr(text, "level", 0)


def _at_level(text: str, level: int) -> str:
    return SubPoint(text, level) if level else text


def _sanitize_point(text: str) -> str:
    return _at_level(_sanitize_text(text), point_level(text))


@dataclass
class Slide:
    title: str = ""
    is_section: bool = False
    # One plain sentence between the title and the content.
    lead: str = ""
    bullets: list[str] = field(default_factory=list)
    notes: str = ""
    # Key figures, when every bullet starts with a bold number.
    figures: list[tuple[str, str]] = field(default_factory=list)
    # (heading, bullets) blocks written with ### headings.
    columns: list[tuple[str, list[str]]] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    code: list[str] = field(default_factory=list)
    # "¹ Source" for the marks in the text above.
    footnotes: list[str] = field(default_factory=list)

    @property
    def has_visuals(self) -> bool:
        return bool(self.columns or self.tables or self.code)

    @property
    def has_sub_points(self) -> bool:
        return any(map(point_level, self.bullets))

    @property
    def has_content(self) -> bool:
        return bool(self.bullets or self.has_visuals)

    def texts(self) -> list[str]:
        """Every visible text on the slide except the title."""
        return [
            *([self.lead] if self.lead else []),
            *self.bullets,
            *(text for heading, items in self.columns for text in (heading, *items)),
            *(cell for table in self.tables for row in table for cell in row),
            *self.footnotes,
            *self.code,
        ]


_FIGURE_RE = re.compile(r"^\*\*([^*]{1,12})\*\*(.+)$")
_FIGURE_START_RE = re.compile(r"^[~<>+−±≈$€£¥-]?\s?\d")
# Three letters or digits before the stop, so "Dr. Lee" stays together.
# A closing quote or bracket can stand on either side of the stop.
_SENTENCE_END_RE = re.compile(
    r"(?:(?<=[^\W_]{3}[.!?؟])|(?<=[»”\")][.!?؟])|(?<=[^\W_]{3}[.!?؟][»”\")]))\s+(?=[^\W\d_a-z])"
)
# "- ", "* ", "+ ", "1. " or "1) ", with the box of a task.
_MARKER_RE = re.compile(r"^(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
# A line across the page: "***", "___" or "- - -".
_RULE_RE = re.compile(r"^([-*_])(?:\s*\1){2,}$")
_TABLE_RULE_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")


def _plain(text: str) -> str:
    """Remove inline Markdown that slides show as raw symbols."""
    return inline_text(text)


def _table_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))
    return [_plain(cell.replace("\\|", "|")) for cell in cells]


def _headings(lines: list[str]) -> list[tuple[int, int]]:
    """(line, level) of the headings outside code."""
    found = []
    fence = ""
    for number, line in enumerate(lines):
        text = line.strip()
        if text.startswith(("```", "~~~")):
            if not fence:
                fence = text[:3]
            elif text.startswith(fence):
                fence = ""
        elif not fence and (heading := _HEADING_RE.match(text)):
            found.append((number, len(heading[1])))
    return found


# Deeper bullets are drawn like the last of these levels.
_MAX_LEVEL = 2


def _parse_slide(raw: str) -> Slide:
    slide = Slide()
    title_level = 0  # 0 for a title without "#"
    subheadings = sum(level == 2 for _, level in _headings(raw.split("\n")))
    fence = ""
    marked: list[str] = []  # bullets with their Markdown, to spot key figures
    plain: list[int] = []  # positions in marked of lines without a list marker
    table: Optional[list[list[str]]] = None
    code: Optional[list[str]] = None
    indents: list[int] = []  # of the bullets that the next one can belong to

    for line in raw.split("\n"):
        stripped = line.strip()
        if stripped.startswith(fence or ("```", "~~~")):
            if code is None:
                code = []
                fence = stripped[:3]
            else:
                if any(part.strip() for part in code):
                    slide.code.append("\n".join(code))
                code = None
                fence = ""
            continue
        if code is not None:
            code.append(line.rstrip())
            continue
        if stripped.startswith("|") and stripped.count("|") > 1:
            if table is None:
                table = []
                slide.tables.append(table)
            if not _TABLE_RULE_RE.match(stripped):
                table.append(_table_row(stripped))
            continue
        table = None
        if not stripped or _RULE_RE.match(stripped):
            continue
        if heading := _HEADING_RE.match(stripped):
            indents = []
            level, text = len(heading[1]), heading[2]
            if level < 3 and (not slide.title or not title_level or level < title_level):
                if slide.title:
                    # The better title replaces it, but its text stays.
                    marked.insert(0, slide.title)
                    slide.bullets.insert(0, slide.title)
                    plain = [0, *(position + 1 for position in plain)]
                slide.title, title_level = _plain(text), level
                slide.is_section = level == 2
            elif level == 2 and subheadings == 1 and not slide.has_content:
                # The subtitle of the slide.
                plain.append(len(marked))
                marked.append(text)
                slide.bullets.append(_plain(text))
            else:
                slide.columns.append((_plain(text), []))
        elif stripped.startswith(">"):
            slide.notes += (slide.notes and "\n") + _plain(stripped[1:])
        elif not slide.title and not _MARKER_RE.match(stripped):
            slide.title = _plain(stripped)
        else:
            text = _MARKER_RE.sub("", stripped)
            if not _plain(text):
                continue
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            while indents and indent < indents[-1] + 2:
                indents.pop()
            point = _at_level(_plain(text), min(len(indents), _MAX_LEVEL))
            if text != stripped:
                indents.append(indent)
            if slide.columns:
                slide.columns[-1][1].append(point)
            else:
                if text == stripped:
                    plain.append(len(marked))
                marked.append(text)
                slide.bullets.append(point)
    if code and any(part.strip() for part in code):
        slide.code.append("\n".join(code))
    slide.tables = [table for table in slide.tables if table]
    if plain == [0] and (len(marked) > 1 or slide.has_visuals):
        marked.pop(0)
        slide.lead = slide.bullets.pop(0)
    if len(slide.columns) == 1 and not (slide.lead or slide.bullets):
        # A lone column compares nothing: its heading introduces a normal list.
        ((slide.lead, slide.bullets),) = slide.columns
        slide.columns = []
        marked = slide.bullets
    matches = [_FIGURE_RE.match(text) for text in marked]
    if 1 <= len(matches) <= 4 and not slide.has_sub_points and all(
        match and _FIGURE_START_RE.match(match[1]) for match in matches
    ):
        slide.figures = [
            (match[1].strip(" :"), _plain(match[2]).lstrip(":–—- ")) for match in matches
        ]
    return slide


def separate_slides(part: str) -> list[str]:
    """Split what should be several slides, when the "---" between them is missing."""
    lines = part.split("\n")
    starts = [0]
    title_level = 0
    for number, level in _headings(lines):
        if level > 2:
            continue
        before = _parse_slide("\n".join(lines[starts[-1] : number]))
        if title_level and level <= title_level and (before.has_content or before.notes or before.lead):
            starts.append(number)
            title_level = level
        else:
            title_level = min(level, title_level or level)
    return ["\n".join(lines[start:end]) for start, end in zip(starts, [*starts[1:], len(lines)])]


def split_slides(markdown: str) -> list[str]:
    """Split a deck at its "---" lines, except those that belong to a code block."""
    lines = markdown.split("\n")
    dividers: list[int] = []
    inside: list[int] = []  # dividers since the open fence
    fence: Optional[int] = None
    for number, line in enumerate(lines):
        text = line.strip()
        if text.startswith("```") and "```" not in text[3:]:
            tag = text.strip("`").strip().lower()
            if fence is not None and not tag:
                block = lines[fence + 1 : number]
                opened = lines[fence].strip().strip("`").strip().lower()
                before = lines[dividers[-1] + 1 if dividers else 0 : fence]
                # A whole deck in one block is still a deck. Under the title of
                # a slide it is an example, where "# " starts a comment.
                if opened in ("markdown", "md") or (
                    not opened
                    and any(part.startswith("# ") for part in block)
                    and not any(part.strip().startswith("# ") for part in before)
                ):
                    dividers += inside
                fence, inside = None, []
            else:
                # A second opening fence: the first one was never closed.
                dividers += inside
                fence, inside = number, []
        elif text == "---":
            (dividers if fence is None else inside).append(number)
    dividers += inside
    parts = []
    start = 0
    for number in [*sorted(dividers), len(lines)]:
        parts.append("\n".join(lines[start:number]))
        start = number + 1
    return parts


_NOTE_MARK_RE = re.compile(r"\[\^([^\]\s]+)\](?!:)")
_NOTE_RE = re.compile(r"^(?:[-*+]\s+)?\[\^([^\]\s]+)\]:\s*(.*)$")
_MATH_CLOSING = {"$$": "$$", r"\[": r"\]"}


def _join_formula(lines: list[str], start: int) -> int:
    """The last line of a formula that opens on line *start* and is closed further down."""
    opening = lines[start].strip()[:2]
    closing = _MATH_CLOSING.get(opening)
    if not closing or closing in lines[start].strip()[2:]:
        return start
    for number in range(start + 1, len(lines)):
        if not lines[number].strip():
            break
        if closing in lines[number]:
            return number
    return start


def _read_lines(raw: str) -> tuple[list[tuple[str, bool]], list[tuple[str, str]]]:
    """The (line, is code) of a slide and its (label, text) footnotes, taken apart."""
    source = raw.split("\n")
    lines: list[tuple[str, bool]] = []
    notes: list[tuple[str, str]] = []
    fence, in_note, number = "", False, 0
    while number < len(source):
        line = source[number]
        text = line.strip()
        number += 1
        if text.startswith(fence or ("```", "~~~")):
            fence = "" if fence else text[:3]
            lines.append((line, True))
            in_note = False
        elif fence:
            lines.append((line, True))
        elif note := _NOTE_RE.match(text):
            notes.append((note[1], note[2]))
            in_note = True
        elif in_note and text and line[0].isspace() and not _MARKER_RE.match(text):
            notes[-1] = (notes[-1][0], f"{notes[-1][1]} {text}".strip())
        else:
            in_note = False
            end = _join_formula(source, number - 1)
            if end >= number:
                line = " ".join([line.rstrip(), *map(str.strip, source[number : end + 1])])
                number = end + 1
            lines.append((line, False))
    return lines, notes


def _place_footnotes(raw_slides: list[str]) -> list[tuple[str, list[str]]]:
    """Each slide with raised numbers for its footnote marks, and the notes to show on it."""
    read = [_read_lines(raw) for raw in raw_slides]
    found = [(label, text, home) for home, (_, notes) in enumerate(read) for label, text in notes]
    labels = list(dict.fromkeys(label for label, _, _ in found))
    numbers = {label: int(label) for label in labels if re.fullmatch(r"[0-9]{1,3}", label)}
    for label in labels:
        if label not in numbers:
            numbers[label] = max(numbers.values(), default=0) + 1

    def raise_marks(line: str) -> str:
        parts = re.split(r"(`[^`]+`)", line)
        for position in range(0, len(parts), 2):
            # "[^1][^2]" is not note 12, and "$x^2$[^1]" is not a power of 21.
            part = re.sub(r"(?<=\])(?=\[\^[^\]\s]+\])", ", ", parts[position])
            part = re.sub(r"(?<=\$)(?=\[\^)", " ", part)
            if any(mark in numbers for mark in _NOTE_MARK_RE.findall(part)):
                parts[position] = _NOTE_MARK_RE.sub(
                    lambda mark: script_text(str(numbers[mark[1]]), "sup")
                    if mark[1] in numbers
                    else mark[0],
                    part,
                )
        return "".join(parts)

    marked = [
        list(
            dict.fromkeys(
                label
                for line, is_code in lines
                if not is_code
                for label in _NOTE_MARK_RE.findall(re.sub(r"`[^`]+`", "", line))
                if label in numbers
            )
        )
        for lines, _ in read
    ]
    # Notes under "Sources", or with nothing else on their slide, are its list.
    listed = set()
    for home, (lines, _) in enumerate(read):
        texts = [line.strip() for line, _ in lines if line.strip()]
        title = _plain(texts[0].lstrip("# ")) if texts else ""
        if not texts or _SOURCES_RE.match(title):
            listed.add(home)

    shown: list[list[tuple[str, str]]] = [[] for _ in read]
    used = set()
    for index, wanted in enumerate(marked):
        for label in wanted:
            # Slides may each start again at 1: take the note on this slide, or the next.
            same = [note for note in found if note[0] == label]
            note = next((note for note in same if note[2] >= index), same[-1])
            used.add(note)
            if note[2] not in listed:
                shown[index].append(note[:2])
    result = []
    for index, (lines, notes) in enumerate(read):
        body = [line if is_code else raise_marks(line) for line, is_code in lines]
        # Nothing points to these, but they are not lost.
        rest = [note for note in notes if (*note, index) not in used]
        if index in listed:
            body += [f"- [{numbers[label]}] {text}" for label, text in notes]
        elif all(is_code is False and (not line.strip() or line.lstrip().startswith("#")) for line, is_code in lines):
            body += [f"- [{numbers[label]}] {text}" for label, text in rest]
        else:
            shown[index] += [note for note in rest if note not in shown[index]]
        footnotes = [
            f"{script_text(str(numbers[label]), 'sup')} {_plain(raise_marks(text))}"
            for label, text in shown[index]
        ]
        result.append(("\n".join(body), footnotes))
    return result


# The longest single text that a cover shows below its title.
COVER_TEXT = 320


def _parse_slides(markdown_content: str) -> list[Slide]:
    raw_slides = split_slides(markdown_content)
    slides = []
    for raw, footnotes in _place_footnotes([raw.strip() for raw in raw_slides if raw.strip()]):
        slide = _parse_slide(raw.strip())
        slide.footnotes = footnotes
        slides.append(slide)
    slides = [slide for slide in slides if slide.title or slide.has_content or slide.notes]

    # A paragraph is hard to read on a slide: show its sentences as a list.
    for index, slide in enumerate(slides):
        if index == 0 and len("".join(slide.bullets)) <= COVER_TEXT:
            continue
        if len(slide.bullets) == 1 and not (slide.lead or slide.figures or slide.has_visuals):
            slide.bullets = _SENTENCE_END_RE.split(slide.bullets[0])

    # If a content slide has no body but has notes, extract a summary bullet
    # from the notes so the slide isn't empty. Title and closing slides have
    # their own design and never need one.
    for index, slide in enumerate(slides):
        if slide.is_section or slide.has_content or not slide.notes:
            continue
        if slide.title and (
            index == 0 or _is_closing_slide(slide, index, _deck_end(slides))
        ):
            continue
        first_sentence = slide.notes.split(".")[0].strip()
        if first_sentence:
            slide.bullets.append(first_sentence + ".")

    return [slide for slide in slides if slide.title or slide.has_content]


_CLOSING_RE = re.compile(
    r"thank\s*you|questions\b|conclusion|key\s*takeaways?|summary|q&a"
    r"|points?\s+cl[ée]s?\b|à\s+retenir|en\s+résumé|\bmerci\b|شكرا|الخلاصة|الخاتمة|أهم\s+النقاط|puntos\s+clave|das\s+wichtigste",
    re.IGNORECASE,
)
_SOURCES_RE = re.compile(r"^(sources|r[eé]f[eé]rences|fuentes|quellen|المصادر|المراجع)(\s*:.*| (used|cited|consulted)\b.*| and references)?$", re.IGNORECASE)


def _is_sources_slide(slide: Slide) -> bool:
    return bool(_SOURCES_RE.match(slide.title.strip()))


def _deck_end(slides: list[Slide]) -> int:
    """Number of slides up to the closing one: a sources slide may follow it."""
    end = len(slides)
    while end and _is_sources_slide(slides[end - 1]):  # A long one takes several slides.
        end -= 1
    return end


def _is_closing_slide(slide: Slide, index: int, total: int) -> bool:
    """True when the last slide is a classic 'thank you' style closer."""
    if index != total - 1 or total < 3:
        return False
    return bool(_CLOSING_RE.search(slide.title or ""))

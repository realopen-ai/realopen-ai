"""Read the Markdown of a report once, for both the PDF and the Word file."""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, replace
from typing import Iterator, List, Optional, Tuple

from markdown_it import MarkdownIt
from markdown_it.rules_block.table import escapedSplit
from markdown_it.token import Token
from markdown_it.tree import SyntaxTreeNode

from app.services.artifacts.report_math import add_formulas, script_text
from app.services.artifacts.report_notes import NOTE_LINK, add_notes, arrange_notes

_PARSER = MarkdownIt("commonmark").enable(["table", "strikethrough"])
# Only the description, as in Word: loading an image would send its address, which a
# web page may have made up, to another site or to a service on this computer.
_PARSER.add_render_rule(
    "image",
    lambda self, tokens, index, options, env: f"<em>{html.escape(tokens[index].content)}</em>",
)
add_notes(_PARSER)
add_formulas(_PARSER)

_TAG_RE = re.compile(r"<!--.*?-->|</?[a-zA-Z][^>]*>", re.DOTALL)
_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
# Simple tags that models write inside a sentence or a table cell.
_INLINE_TAG_RE = re.compile(r"<(/?)(b|strong|i|em|sub|sup)>", re.IGNORECASE)
_SAME_TAG = {"b": "strong", "i": "em"}
_TASK_RE = re.compile(r"^\[([ xX])\]\s+")
# Bold marks without their other half, but not the power in "2 ** 3".
_UNCLOSED_RE = re.compile(r"\*\*(?=\S)|(?<=\S)\*\*")
_REFERENCE_RE = re.compile(r"^\[\d+\]")
_ADDRESS_RE = re.compile(r"""\bhttps?://[^\s<>"“”«»|\\^`{}]+""", re.IGNORECASE)


@dataclass(frozen=True)
class Segment:
    """A piece of a sentence with one style."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strike: bool = False
    position: Optional[str] = None  # "sub" or "sup"
    link: Optional[str] = None


def _clean_inline(children: List[Token]) -> List[Token]:
    cleaned: List[Token] = []
    opened: List[str] = []
    for position, token in enumerate(children):
        following = children[position + 1] if position + 1 < len(children) else None
        if token.type == "html_inline":
            tag = _INLINE_TAG_RE.fullmatch(token.content.strip())
            if _BREAK_RE.fullmatch(token.content.strip()):
                cleaned.append(Token("hardbreak", "br", 0))
            elif tag:
                name = _SAME_TAG.get(tag[2].lower(), tag[2].lower())
                if not tag[1]:
                    opened.append(name)
                    cleaned.append(Token(f"{name}_open", name, 1))
                elif opened and opened[-1] == name:
                    opened.pop()
                    cleaned.append(Token(f"{name}_close", name, -1))
            continue  # Any other tag is left out, its text stays.
        if (
            token.type == "softbreak"
            and following is not None
            and _REFERENCE_RE.match(following.content)
        ):
            token = Token("hardbreak", "br", 0)  # A list of sources, one per line.
        cleaned.append(token)
    cleaned += [Token(f"{name}_close", name, -1) for name in reversed(opened)]
    return cleaned


def _address_end(address: str) -> int:
    """Length of an address without the punctuation of its sentence."""
    end = len(address)
    while end:
        last = address[end - 1]
        if last in ".,;:!?'’*_…،؛؟":
            end -= 1
        elif last in ")]" and address.count(last, 0, end) > address.count(
            "(" if last == ")" else "[", 0, end
        ):
            end -= 1
        else:
            break
    return end


def _link_addresses(children: List[Token]) -> List[Token]:
    """Make the web addresses typed as plain text clickable."""
    linked: List[Token] = []
    inside = 0
    for token in children:
        inside += {"link_open": 1, "link_close": -1}.get(token.type, 0)
        if token.type != "text" or inside:
            linked.append(token)
            continue
        text, start = token.content, 0
        for match in _ADDRESS_RE.finditer(text):
            address = match[0][: _address_end(match[0])]
            if not address.partition("://")[2]:
                continue
            if match.start() > start:
                linked.append(Token("text", "", 0, content=text[start : match.start()]))
            href = {"href": _PARSER.normalizeLink(address)}
            linked += [
                Token("link_open", "a", 1, attrs=href),
                Token("text", "", 0, content=address),
                Token("link_close", "a", -1),
            ]
            start = match.start() + len(address)
        if start < len(text):
            linked.append(Token("text", "", 0, content=text[start:]) if start else token)
    return linked


def _slug(text: str, used: set) -> str:
    base = re.sub(r"[^\w]+", "-", text.casefold()).strip("-") or "section"
    slug, number = base, 1
    while slug in used:
        number += 1
        slug = f"{base}-{number}"
    used.add(slug)
    return slug


def _cells(line: str) -> List[str]:
    cells = escapedSplit(re.sub(r"^[\s>]*\|?", "", line).rstrip().removesuffix("|"))
    while cells and not cells[-1].strip():
        cells.pop()
    return cells


def _keep_all_cells(markdown: str) -> str:
    """Widen tables whose rows have more cells than the header.

    Markdown drops the extra cells. It also ends a cell at a "|" in `code`.
    """
    lines = markdown.split("\n")
    tokens = _PARSER.parse(markdown)
    for start, token in enumerate(tokens):
        if token.type != "table_open" or not token.map:
            continue
        columns = 0
        for cell in tokens[start:]:
            if cell.type == "thead_close":
                break
            columns += cell.type == "th_open"
        first, end = token.map
        widest = columns
        for number in range(first + 2, end):
            width = len(_cells(lines[number]))
            if width > columns:
                escaped = re.sub(
                    r"`[^`]+`",
                    lambda code: re.sub(r"(?<!\\)\|", r"\\|", code[0]),
                    lines[number],
                )
                if len(_cells(escaped)) <= columns:
                    lines[number] = escaped
                    continue
            widest = max(widest, width)
        if widest > columns:
            for number, cell in ((first, " |"), (first + 1, "---|")):
                line = lines[number].rstrip()
                lines[number] = line + ("" if line.endswith("|") else "|") + cell * (
                    widest - columns
                )
    return "\n".join(lines)


def _tokens(markdown: str) -> List[Token]:
    tokens: List[Token] = []
    used: set = set()
    for token in arrange_notes(_PARSER.parse(_keep_all_cells(markdown))):
        if token.type == "html_block":
            text = html.unescape(_TAG_RE.sub("", _BREAK_RE.sub("\n", token.content))).strip()
            if not text:
                continue
            content = Token("inline", "", 0, content=text)
            content.children = [Token("text", "", 0, content=text)]
            tokens += [
                Token("paragraph_open", "p", 1, block=True),
                content,
                Token("paragraph_close", "p", -1, block=True),
            ]
            continue
        if token.type in ("th_open", "td_open") and token.attrGet("style"):
            # Arabic tables start on the right.
            style = str(token.attrGet("style"))
            token.attrSet("style", style.replace("left", "start").replace("right", "end"))
        if token.type == "inline":
            token.children = _clean_inline(token.children or [])
            if tokens and tokens[-1].type == "heading_open":
                tokens[-1].attrSet("id", _slug(plain_text(token.children), used))
            elif len(tokens) > 1 and tokens[-2].type == "list_item_open" and token.children:
                first = token.children[0]
                task = _TASK_RE.match(first.content)
                if first.type == "text" and task:
                    box = "☐" if task[1] == " " else "☑"
                    first.content = f"{box} {first.content[task.end() :]}"
            token.children = _link_addresses(token.children)
        tokens.append(token)
    _measure_tables(tokens)
    return tokens


# Letters across a page, at the normal size of a table and at the small one.
_PAGE_LETTERS, _SMALL_LETTERS = 96, 120
_CELL_PADDING = 3
# A longer word is cut, so that it does not take the room of the other columns.
_LONGEST_WORD = 45


def _column_shares(columns: List[List[str]]) -> Tuple[List[float], bool]:
    """How to divide the width of a table, and whether its words need a small size."""
    needed, numbers = [], []
    for texts in columns:
        # The bold letters of the header are wider.
        words = [
            (len(word) if row else math.ceil(len(word) * 1.12), word)
            for row, text in enumerate(texts)
            for word in re.split(r"[\s/?&-]+", text)
        ]
        needed.append(_CELL_PADDING + max(length for length, _ in words))
        # "1,200,000" on two lines would be read as another amount.
        numbers.append(
            _CELL_PADDING
            + max((length for length, word in words if not re.search(r"[^\W\d_]", word)), default=0)
        )
    wide = sum(needed) > _PAGE_LETTERS
    letters = _SMALL_LETTERS if wide else _PAGE_LETTERS
    # Cut the longest words only: short ones stay whole beside them.
    limit = _LONGEST_WORD

    def cut() -> List[int]:
        return [min(need, max(limit, number)) for need, number in zip(needed, numbers)]

    while limit > 1 and sum(cut()) > letters:
        limit -= 1
    needed = cut()
    wanted = [
        max(need, min(_LONGEST_WORD, max(map(len, texts)))) for need, texts in zip(needed, columns)
    ]
    extra = sum(wanted) - sum(needed)
    share = max(0.0, min(1.0, (letters - sum(needed)) / extra)) if extra else 0
    widths = [need + share * (want - need) for need, want in zip(needed, wanted)]
    return [width / sum(widths) for width in widths], wide


def _measure_tables(tokens: List[Token]) -> None:
    """Note the width of each column. Tables too wide for the page get the class "wide"."""
    table: Optional[Token] = None
    columns: List[List[str]] = []
    heads: List[Token] = []
    column = 0
    for token in tokens:
        if token.type == "table_open":
            table, columns, heads = token, [], []
        elif token.type == "tr_open":
            column = 0
        elif token.type == "th_open":
            heads.append(token)
        elif token.type == "inline" and table:
            if column == len(columns):
                columns.append([])
            columns[column].append(plain_text(token.children or []))
            column += 1
        elif token.type == "table_close" and table:
            shares, wide = _column_shares(columns)
            table.meta["shares"] = shares
            if wide:
                table.attrSet("class", "wide")
                for head, share in zip(heads, shares):
                    style = str(head.attrGet("style") or "")
                    head.attrSet("style", f"{style};width:{share:.1%}".lstrip(";"))
            table = None


def plain_text(children: List[Token]) -> str:
    return "".join(
        " " if token.type in ("softbreak", "hardbreak") else token.content
        for token in children
        if not token.meta.get("note")
    ).strip()


def markdown_to_html(markdown: str) -> str:
    return _PARSER.renderer.render(_tokens(markdown), _PARSER.options, {})


def markdown_blocks(markdown: str) -> List[SyntaxTreeNode]:
    """The paragraphs, headings, lists, tables and other blocks of a report."""
    return list(SyntaxTreeNode(_tokens(markdown)).children)


def inline_segments(node: SyntaxTreeNode, style: Segment = Segment("")) -> Iterator[Segment]:
    """The text of a block, cut where its style changes."""
    for child in node.children:
        kind = child.type
        if kind == "text":
            if child.content:
                yield replace(style, text=child.content)
        elif kind == "code_inline":
            yield replace(style, text=child.content, code=True)
        elif kind == "softbreak":
            yield replace(style, text=" ")
        elif kind == "hardbreak":
            yield replace(style, text="\n")
        elif kind == "image":
            yield replace(style, text=child.content, italic=True)
        elif kind == "strong":
            yield from inline_segments(child, replace(style, bold=True))
        elif kind == "em":
            yield from inline_segments(child, replace(style, italic=True))
        elif kind == "s":
            yield from inline_segments(child, replace(style, strike=True))
        elif kind in ("sub", "sup"):
            yield from inline_segments(child, replace(style, position=kind))
        elif kind == "link":
            yield from inline_segments(child, replace(style, link=str(child.attrs.get("href"))))
        else:
            yield from inline_segments(child, style)


def is_note_mark(segment: Segment) -> bool:
    return (segment.link or "").startswith(NOTE_LINK)


def block_text(node: SyntaxTreeNode) -> str:
    """The text of a block on one line, without the numbers of its footnotes."""
    return (
        "".join(
            script_text(segment.text, segment.position)
            for segment in inline_segments(node)
            if not is_note_mark(segment)
        )
        .replace("\n", " ")
        .strip()
    )


def inline_text(markdown: str, addresses: bool = True) -> str:
    """One line of Markdown as plain text, with the address of its links."""
    # Names such as __init__ are more likely than bold text written with underscores.
    parts = re.split(r"(`[^`]+`)", markdown)
    parts[::2] = [re.sub(r"(?<!\\)_", r"\\_", part) for part in parts[::2]]
    tokens = _PARSER.parseInline("".join(parts), {"escaped_underscores": True})
    for token in tokens:
        token.children = _clean_inline(token.children or [])
    text, previous = "", None
    for segment in inline_segments(SyntaxTreeNode(tokens)):
        if previous and previous != segment.link:
            text += f" ({previous})"
        web = addresses and re.match(r"https?:", segment.link or "", re.IGNORECASE)
        previous = segment.link if web else None
        text += (
            segment.text
            if segment.code
            else script_text(_UNCLOSED_RE.sub("", segment.text), segment.position)
        )
    if previous:
        text += f" ({previous})"
    return text.replace("\n", " ").strip()

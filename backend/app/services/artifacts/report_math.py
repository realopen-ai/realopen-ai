"""Simple formulas as readable text: "$E = mc^2$" becomes E = mc with a raised 2.

There is no real typesetting here. A formula that cannot be written on one line
without changing its meaning is left as it was typed, and so are prices.
"""

from __future__ import annotations

import re
from typing import List, NamedTuple, Optional

from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline


class Piece(NamedTuple):
    text: str
    position: Optional[str] = None  # "sub" or "sup"


_LETTERS = {
    name: letter
    for names, letters in (
        (
            "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa",
            "αβγδεεζηθϑικ",
        ),
        ("lambda mu nu xi pi rho sigma tau upsilon phi varphi chi psi omega", "λμνξπρστυφφχψω"),
        ("Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega", "ΓΔΘΛΞΠΣΥΦΨΩ"),
        (
            "infty partial nabla ell hbar emptyset varnothing forall exists angle prime",
            "∞∂∇ℓℏ∅∅∀∃∠′",
        ),
        ("sum prod int circ degree ldots dots cdots", "∑∏∫°°………"),
    )
    for name, letter in zip(names.split(), letters)
}
# Written with a space on both sides.
_RELATIONS = dict(
    zip(
        "times cdot div pm mp leq le geq ge neq ne approx equiv sim propto ll gg to rightarrow "
        "leftarrow Rightarrow implies Leftrightarrow iff in notin subset subseteq cup cap "
        "land wedge lor vee mid parallel perp".split(),
        "×·÷±∓≤≤≥≥≠≠≈≡∼∝≪≫→→←⇒⇒⇔⇔∈∉⊂⊆∪∩∧∧∨∨|∥⊥",
    )
)
_FUNCTIONS = set(
    "sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp max min sup inf "
    "lim det dim gcd arg Pr".split()
)
_SPACES = {",": " ", ";": " ", ":": " ", " ": " ", "!": "", "quad": "  ", "qquad": "  "}
_IGNORED = {"left", "right", "displaystyle", "textstyle", "limits", "nolimits"} | {
    size + side for size in ("big", "Big", "bigg", "Bigg") for side in ("", "l", "r")
}
_TEXTS = {"text", "textrm", "textit", "textbf", "mathrm", "mathbf", "mathit", "operatorname"}
_SETS = dict(zip("NZQRC", "ℕℤℚℝℂ"))
_ACCENTS = {"bar": "\u0304", "overline": "\u0304", "hat": "\u0302", "tilde": "\u0303"}
_ROOTS = {"2": "√", "3": "∛", "4": "∜"}
_PLAIN_RE = re.compile(r"[A-Za-z0-9+\-=<>/*()\[\]|.,:;!'%°\u0370-\u03ff\u2190-\u22ff×·÷±−√²³]")
_LONGEST = 1000
_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_SCRIPTS = {
    "sup": dict(zip("0123456789+−-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱ")),
    "sub": dict(zip("0123456789+−-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")),
}

# "1st", "2e": raised by HTML tags, and read well on the line.
_ORDINALS = {"st", "nd", "rd", "th", "e", "er", "re", "ère", "ème", "TM"}


def script_text(text: str, position: Optional[str]) -> str:
    """Raised or lowered text where letters have a single size: "x²", "x^(a/b)"."""
    small = _SCRIPTS.get(position or "")
    if not small or not text.strip():
        return text
    if all(char in small for char in text):
        return "".join(small[char] for char in text)
    if text in _ORDINALS:
        return text
    mark = "^" if position == "sup" else "_"
    return f"{mark}{text}" if len(text) == 1 else f"{mark}({text})"


class _Unreadable(ValueError):
    """The formula needs more than a line of text."""


class _Reader:
    def __init__(self, source: str):
        self.source = source
        self.at = 0

    def peek(self) -> str:
        return self.source[self.at : self.at + 1]

    def skip_spaces(self) -> None:
        while self.peek().isspace():
            self.at += 1

    def command(self) -> str:
        """The name after a backslash, without the space that ends it."""
        found = re.compile(r"\\([A-Za-z]+|.)", re.DOTALL).match(self.source, self.at)
        if not found:
            raise _Unreadable
        self.at = found.end()
        if found[1].isalpha():
            self.skip_spaces()
        return found[1]

    def group(self, opening: str = "{", closing: str = "}") -> str:
        """The text between two braces, which may hold others."""
        start, depth = self.at + 1, 0
        while self.at < len(self.source):
            char = self.source[self.at]
            if char == "\\":
                self.at += 1
            elif char == opening:
                depth += 1
            elif char == closing:
                depth -= 1
                if not depth:
                    self.at += 1
                    return self.source[start : self.at - 1]
            self.at += 1
        raise _Unreadable

    def argument(self, number: str = r"\d") -> str:
        """What a command or a "^" applies to."""
        self.skip_spaces()
        if self.peek() == "{":
            return self.group()
        if self.peek() == "\\":
            start = self.at
            if self.command() not in _LETTERS:
                raise _Unreadable
            return self.source[start : self.at].strip()
        found = re.compile(rf"{number}|[A-Za-z*'′+-]").match(self.source, self.at)
        if not found:
            raise _Unreadable
        self.at = found.end()
        # In "x_max" only the "m" would be lowered, which nobody means.
        if found[0].isalpha() and re.match(r"[A-Za-z]", self.peek()):
            raise _Unreadable
        if found[0] in "+-" and self.peek().isalnum():
            raise _Unreadable
        return found[0]


def _flat(pieces: List[Piece]) -> str:
    return "".join(piece.text for piece in pieces)


def _base(pieces: List[Piece]) -> str:
    """The text without its raised and lowered parts."""
    return "".join(piece.text for piece in pieces if not piece.position).strip()


def _is_single(pieces: List[Piece]) -> bool:
    """True for "x", "12", "dx" or "x²", which need no brackets around them."""
    base = _base(pieces)
    return bool(
        re.fullmatch(r"\d+(?:\.\d+)?|[dΔδ∂]?[^\W\d_][\u0300-\u036f]?|∞|[^\W\d_]?\([^()]*\)", base)
    )


def _bracketed(pieces: List[Piece]) -> List[Piece]:
    return [Piece("("), *pieces, Piece(")")]


def _pieces(source: str) -> List[Piece]:
    reader = _Reader(source)
    found: List[Piece] = []

    def last() -> str:
        return _flat(found)[-1:]

    def spaced(text: str) -> None:
        found.append(Piece(f" {text} "))

    def stands_alone() -> bool:
        """Whether nothing right after this point is multiplied with it."""
        rest = reader.source[reader.at :].lstrip()
        relation = re.match(r"\\([A-Za-z]+|.)", rest)
        if relation:
            return relation[1] in _RELATIONS or relation[1] in ("right", ",", ";", "quad", "qquad")
        return not rest or rest[0] in "+-=<>),.;:]|"

    def no_script() -> None:
        if re.match(r"\s*[\^_!']", reader.source[reader.at :]):
            raise _Unreadable

    while reader.at < len(reader.source):
        char = reader.peek()
        if char.isspace():
            reader.skip_spaces()
            found.append(Piece(" "))
        elif char in "^_":
            reader.at += 1
            # TeX only raises the 1 of "10^12", but nobody means that.
            script = _pieces(reader.argument(r"[+-]?\d+"))
            inner = "".join(script_text(*piece) for piece in script)
            if not inner.strip() or re.search(r"[\^_]", inner):
                raise _Unreadable
            text = re.sub(r"\s*([^\w\s,])\s*", r"\1", inner).strip()
            raised = "sup" if char == "^" else "sub"
            found.append(Piece(text, None if text in ("°", "′") else raised))
        elif char == "{":
            start, inner = reader.at, reader.group()
            if re.match(r"\s*[\^_]", reader.source[reader.at :]):
                pieces = _pieces(inner)
                if pieces and not _is_single(pieces):
                    raise _Unreadable
                found += pieces
            else:
                # The same without the braces, which only group.
                reader.source = reader.source[:start] + inner + reader.source[reader.at :]
                reader.at = start
        elif char == "\\":
            name = reader.command()
            if name in _LETTERS:
                found.append(Piece(_LETTERS[name]))
            elif name in _RELATIONS:
                spaced(_RELATIONS[name])
            elif name in _FUNCTIONS:
                found.append(Piece((" " if last().isalnum() else "") + name))
                if reader.peek() and reader.peek() not in "^_({[)}],":
                    found.append(Piece(" "))
            elif name in _SPACES:
                found.append(Piece(_SPACES[name]))
            elif name in _IGNORED:
                if reader.peek() == ".":
                    raise _Unreadable  # A bracket on one side only.
            elif name in _TEXTS:
                text = reader.group() if reader.peek() == "{" else ""
                if not text or re.search(r"[\\${}]", text):
                    raise _Unreadable
                found.append(Piece(text))
            elif name == "mathbb":
                letter = _SETS.get(reader.argument())
                if not letter:
                    raise _Unreadable
                found.append(Piece(letter))
            elif name in _ACCENTS:
                letter = _flat(_pieces(reader.argument()))
                if len(letter) != 1 or not letter.isalpha():
                    raise _Unreadable
                found.append(Piece(letter + _ACCENTS[name]))
            elif name in ("frac", "dfrac", "tfrac"):
                before = last()
                top, bottom = _pieces(reader.argument()), _pieces(reader.argument())
                no_script()
                if not _flat(top).strip() or not _flat(bottom).strip():
                    raise _Unreadable
                if before.isdigit() and _flat([*top, *bottom]).isdigit():
                    raise _Unreadable  # "1 1/2" is one and a half, not a product.
                if re.search(r"[^\w\u0300-\u036f.%°∂∇√]", _base(top)) and not _is_single(top):
                    top = _bracketed(top)
                if not _is_single(bottom):
                    bottom = _bracketed(bottom)
                fraction = [*top, Piece("/"), *bottom]
                joined = bool(before) and (before.isalnum() or before in ")]!°′%")
                # "a ÷ b/c" and "sin a/b" would be read as (a ÷ b)/c and (sin a)/b.
                joined = joined or bool(re.search(r"(?:[/÷]|[a-z]{2})$", _base(found)))
                if joined or not stands_alone():
                    fraction = _bracketed(fraction)
                found += fraction
            elif name == "sqrt":
                degree = reader.group("[", "]") if reader.peek() == "[" else "2"
                inner = _pieces(reader.argument())
                no_script()
                if degree not in _ROOTS or not _flat(inner).strip():
                    raise _Unreadable
                if not _is_single(inner) or any(p.position for p in inner) or not stands_alone():
                    inner = _bracketed(inner)
                found += [Piece(_ROOTS[degree]), *inner]
            elif name in "%$#&_{}":
                found.append(Piece(name))
            elif name == "|":
                found.append(Piece("‖"))
            else:
                raise _Unreadable
        elif _PLAIN_RE.match(char):
            reader.at += 1
            found.append(Piece({"-": "−", "'": "′"}.get(char, char)))
        else:
            raise _Unreadable
    return found


def formula(source: str) -> Optional[List[Piece]]:
    """A formula as text with raised and lowered parts, or None to leave it alone."""
    source = source.strip()
    try:
        found = _pieces(source)
    except (_Unreadable, RecursionError):
        return None
    pieces: List[Piece] = []
    for piece in found:
        # Join the text between raised and lowered parts, with single spaces.
        if pieces and not piece.position and not pieces[-1].position:
            pieces[-1] = Piece(re.sub(r"\s+", " ", pieces[-1].text + piece.text))
        else:
            pieces.append(piece)
    if pieces:
        pieces[0] = pieces[0]._replace(text=pieces[0].text.lstrip())
        pieces[-1] = pieces[-1]._replace(text=pieces[-1].text.rstrip())
    return [piece for piece in pieces if piece.text] or None


def _is_formula(source: str, delimiter: str) -> bool:
    """Whether the text between two marks is mathematics, and not between two prices."""
    if len(source) > _LONGEST:
        return False
    if re.search(r"\\[A-Za-z]", source):
        return True
    # Two words in a row are a sentence.
    if re.search(r"[^\W\d_]{2,}[\s,]+[^\W\d_]{2,}", source) or re.search(r"[`\"“”]|://", source):
        return False
    if not source.strip() or source.strip()[-1] in "+-=<>/*^_,;:.([{":
        return False
    if delimiter == "$" and source[0].isdigit():
        return bool(re.search(r"[\\^_=]", source)) and not _WORD_RE.search(source)
    # In "\\[a/b\\]" the backslashes may only protect the brackets.
    if re.search(r"[\^_=<>+]" if delimiter[0] == "\\" else r"[\^_=<>+*/]", source):
        return True
    if delimiter[0] == "$":  # "$n - 1$", "$f(x)$", "$(x, y)$"
        return bool(re.match(r"\s*-?[A-Za-z(|]", source)) and not _WORD_RE.search(source)
    return delimiter == r"\(" and bool(re.fullmatch(r"\s*[A-Za-z]'?(\([^()]*\))?\s*", source))


_CLOSING = {"$": "$", "$$": "$$", r"\(": r"\)", r"\[": r"\]"}


def _formula_rule(state: StateInline, silent: bool) -> bool:
    source, start = state.src, state.pos
    if source[start] not in "$\\":
        return False
    opening = source[start : start + 2]
    if opening not in _CLOSING:
        opening = source[start]
        if opening != "$":
            return False
    inside = start + len(opening)
    end = source.find(_CLOSING[opening], inside)
    while opening[0] == "$" and end > 0 and source[end - 1] == "\\":
        end = source.find(_CLOSING[opening], end + 1)
    if end <= inside:
        return False
    text = source[inside:end]
    if opening == "$" and (
        # "$5 and $10", "US$5", "$HOME/$USER"
        text[0].isspace()
        or text[-1].isspace()
        or source[end + 1 : end + 2].isdigit()
        or re.match(r"[A-Za-z0-9]", source[start - 1 : start])
    ):
        return False
    if state.env.get("escaped_underscores"):
        text = text.replace(r"\_", "_")
    if "\n\n" in text or not _is_formula(text, opening):
        return False
    pieces = formula(text)
    if pieces is None and not re.search(r"\\[A-Za-z]", text):
        return False
    if not silent:
        if pieces is None:
            # As typed, so that "_" and "*" in it are not read as Markdown.
            for number, line in enumerate(f"{opening}{text}{_CLOSING[opening]}".split("\n")):
                if number:
                    state.push("hardbreak", "br", 0)
                state.push("text", "", 0).content = line
            pieces = []
        else:
            # Kept in one piece, or an Arabic page would start with its end.
            state.push("formula_open", "span", 1).attrs = {"class": "formula"}
        for piece in pieces:
            if piece.position:
                state.push(f"{piece.position}_open", piece.position, 1)
            state.push("text", "", 0).content = piece.text
            if piece.position:
                state.push(f"{piece.position}_close", piece.position, -1)
        if pieces:
            state.push("formula_close", "span", -1)
    state.pos = end + len(opening)
    return True


def _formula_block_rule(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """A formula on lines of its own, where "- b" does not start a list."""
    if state.is_code_block(start):
        return False
    first = state.src[state.bMarks[start] + state.tShift[start] : state.eMarks[start]].rstrip()
    opening = first[:2]
    if opening not in ("$$", r"\["):
        return False
    closing = _CLOSING[opening]
    line, text = start, first[2:]
    while closing not in text:
        line += 1
        if line >= end or state.isEmpty(line) or state.sCount[line] < state.blkIndent:
            return False
        text += "\n" + state.getLines(line, line + 1, state.blkIndent, False).strip()
    text, _, after = text.partition(closing)
    if after.strip(" .,;") or not _is_formula(text, opening):
        return False
    if silent:
        return True
    state.line = line + 1
    state.push("paragraph_open", "p", 1).map = [start, state.line]
    content = state.push("inline", "", 0)
    content.content = f"{opening}{text}{closing}{after.rstrip()}"
    content.map = [start, state.line]
    content.children = []
    state.push("paragraph_close", "p", -1)
    return True


def add_formulas(parser: MarkdownIt) -> None:
    parser.block.ruler.before("blockquote", "formula", _formula_block_rule, {"alt": ["paragraph"]})
    parser.inline.ruler.before("escape", "formula", _formula_rule)

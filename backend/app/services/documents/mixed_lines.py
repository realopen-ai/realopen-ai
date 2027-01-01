"""Read lines that hold both Arabic and Latin words in the order they were written.

A page only tells where each letter stands. In a mixed line, each language runs
its own way inside a line that has a direction too, so the order is rebuilt from
the places, as the Unicode rules for display would have put them there.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable, List, Optional, Tuple

LTR, RTL = "L", "R"
_PAIRS = ("()", "[]", "{}", "«»")
# "1,250.50" and "12/05/2024" are one number.
_NUMBER = re.compile(r"\d+(?:[.,:/\-]\d+)*")


def _direction(text: str) -> Optional[str]:
    if "\u0180" <= text[:1] <= "\u024f":
        # Some programs store the joined letters of an Arabic font under these.
        return None
    kind = unicodedata.bidirectional(text[:1])
    if kind in ("R", "AL"):
        return RTL
    return LTR if kind == "L" else None


def _shapes(chars: List[Any]) -> List[List[Any]]:
    """Letters from left to right. Those of one shape, and vowel marks, stay together."""
    shapes: List[List[Any]] = []
    marks = []
    for char in chars:
        if char.box is None or char.text.isspace():
            continue
        if unicodedata.category(char.text[:1]) == "Mn":
            marks.append(char)
        elif shapes and shapes[-1][0].box == char.box:
            shapes[-1].append(char)
        else:
            shapes.append([char])
    shapes.sort(key=lambda shape: shape[0].box[0] + shape[0].box[2])
    for mark in marks:
        if not shapes:
            return []
        middle = mark.box[0] + mark.box[2]
        min(shapes, key=lambda s: abs(s[0].box[0] + s[0].box[2] - middle)).append(mark)
    return shapes


def _with_spaces(chars: List[Any], space: Callable[[], Any]) -> List[List[Any]]:
    """The shapes from left to right, with a space wherever the page has one."""
    word, words = 0, {}
    spaces = []
    for char in chars:
        if char.box is None or char.text.isspace():
            word += 1
            if char.box is not None:
                spaces.append((char.box[0] + char.box[2]) / 2)
        else:
            words[id(char)] = word
    placed: List[List[Any]] = []
    shapes = _shapes(chars)
    heights = sorted(shape[0].box[3] - shape[0].box[1] for shape in shapes)
    height = heights[len(heights) // 2]
    for shape in shapes:
        if placed:
            before, after = placed[-1][0], shape[0]
            start, end = before.box[2], after.box[0]
            middles = (sum(before.box[::2]) / 2, sum(after.box[::2]) / 2)
            same_word = words[id(before)] == words[id(after)]
            if any(middles[0] < at < middles[1] for at in spaces) or (
                end - start > height * (0.45 if same_word else 0.3)
            ):
                placed.append([space()])
        placed.append(shape)
    return placed


def _directions(shapes: List[List[Any]], base: str, numbers_apart: bool) -> List[str]:
    """Which way each shape runs, for a line that runs to *base*."""
    text = "".join(shape[0].text[:1] for shape in shapes)
    own = [_direction(letter) for letter in text]
    for match in _NUMBER.finditer(text):
        left = next((kind for kind in reversed(own[: match.start()]) if kind), base)
        right = next((kind for kind in own[match.end() :] if kind), base)
        # A page cannot tell "rue 12" from "12 rue" in an Arabic line. It is read
        # as it looks, unless the brackets around it say otherwise.
        with_words = left if left == right or not numbers_apart else RTL
        if left != right and not numbers_apart:
            with_words = LTR if left == LTR else base
        own[match.start() : match.end()] = [with_words] * len(match.group())
    resolved: List[str] = []
    for index, kind in enumerate(own):
        if kind is None:
            left = next((k for k in reversed(own[:index]) if k), base)
            right = next((k for k in own[index:] if k), base)
            kind = left if left == right else base
        resolved.append(kind)
    return resolved


def _logical(shapes: List[List[Any]], base: str, numbers_apart: bool) -> List[Any]:
    kinds = _directions(shapes, base, numbers_apart)
    runs: List[Tuple[str, List[List[Any]]]] = []
    for kind, shape in zip(kinds, shapes):
        if runs and runs[-1][0] == kind:
            runs[-1][1].append(shape)
        else:
            runs.append((kind, [shape]))
    if base == RTL:
        runs.reverse()
    chars: List[Any] = []
    for kind, run in runs:
        if kind == RTL:
            run = run[::-1]
            letters = "".join(shape[0].text[:1] for shape in run)
            for match in _NUMBER.finditer(letters):  # still from left to right
                start, end = match.span()
                run[start:end] = run[start:end][::-1]
        chars += [char for shape in run for char in shape]
    return _with_pairs(chars)


def _with_pairs(chars: List[Any]) -> List[Any]:
    """Open brackets before they close: what is stored can be either of the two."""
    for pair in _PAIRS:
        found = [index for index, char in enumerate(chars) if char.text in pair]
        if not found or len(found) % 2:
            continue
        turned = list(chars)
        for turn, index in enumerate(found):
            turned[index] = type(chars[index])(pair[turn % 2], chars[index].box)
        depth, balanced = 0, True
        for index in found:
            depth += 1 if chars[index].text == pair[0] else -1
            balanced = balanced and depth >= 0
        # One pair inside another stays when it is written like one.
        if not balanced or depth or _faults(turned) < _faults(chars):
            chars = turned
    return chars


def _faults(chars: List[Any]) -> int:
    """Brackets with a space inside, or without one outside."""
    text = "".join(char.text for char in chars)
    return len(re.findall(r"[(\[{]\s|\s[)\]}]|\w[(\[{«]|[)\]}»]\w", text))


def line_direction(
    chars: List[Any], left: Optional[float] = None, right: Optional[float] = None
) -> str:
    """The direction of a line on a page whose text goes from *left* to *right*."""
    shapes = _shapes(chars)
    if left is not None and right is not None:
        start, end = shapes[0][0].box[0], max(shape[0].box[2] for shape in shapes)
        near = max(shape[0].box[3] - shape[0].box[1] for shape in shapes)
        at_left, at_right = start - left < near, right - end < near
        if at_left != at_right:
            return LTR if at_left else RTL
    kinds = [kind for shape in shapes if (kind := _direction(shape[0].text))]
    if not kinds or kinds[0] == kinds[-1]:
        return kinds[0] if kinds else LTR
    return RTL if kinds.count(RTL) * 2 > len(kinds) else LTR


def is_level(chars: List[Any]) -> bool:
    """Whether the letters stand beside each other, and not below."""
    boxes = [char.box for char in chars if char.box and not char.text.isspace()]
    heights = sorted(box[3] - box[1] for box in boxes)
    middles = sorted((box[1] + box[3]) / 2 for box in boxes)
    return middles[-1] - middles[0] <= 2 * heights[-1]


def _sides(shapes: List[List[Any]]) -> List[List[Any]]:
    """Parts far from each other, such as French on the left and Arabic on the right."""
    heights = sorted(shape[0].box[3] - shape[0].box[1] for shape in shapes)
    far = 3 * heights[len(heights) // 2]
    sides: List[List[Any]] = [[]]
    for before, shape in zip([None, *shapes], shapes):
        if before and shape[0].box[0] - before[0].box[2] > far:
            sides.append([])
        sides[-1] += shape
    return sides


def in_written_order(
    chars: List[Any], base: str, sides_from: str, space: Callable[[], Any]
) -> List[Any]:
    """The letters of a mixed line, without its end.

    *sides_from* tells which side is read first when two stand far apart.
    """
    spaces = {id(char) for char in chars if char.box is None or char.text.isspace()}
    sides = _sides(_shapes(chars))
    if len(sides) > 1:
        ordered: List[Any] = []
        for side in sides if sides_from == LTR else reversed(sides):
            own = {id(char) for char in side}
            part = [char for char in chars if id(char) in own or id(char) in spaces]
            ordered += [*([space()] if ordered else []), *_side_in_order(part, None, space)]
        return ordered
    return _side_in_order(chars, base, space)


def _side_in_order(chars: List[Any], base: Optional[str], space: Callable[[], Any]) -> List[Any]:
    shapes = _with_spaces(chars, space)
    base = base or line_direction(chars)
    return min((_logical(shapes, base, apart) for apart in (False, True)), key=_faults)


def same_line(pieces: List[List[Any]], piece: List[Any]) -> bool:
    """Whether *piece* stands beside *pieces*, which PDFium took for other lines."""

    def area(chars: List[Any]) -> Optional[Tuple[float, float, float, float]]:
        boxes = [char.box for char in chars if char.box and not char.text.isspace()]
        if not boxes:
            return None
        left, top, right, bottom = zip(*boxes)
        return min(left), min(top), max(right), max(bottom)

    new = area(piece)
    if new is None:
        return False
    for other in map(area, pieces):
        if other is None:
            return False
        shared = min(new[3], other[3]) - max(new[1], other[1])
        if shared * 2 < min(new[3] - new[1], other[3] - other[1]):
            return False
        if min(new[2], other[2]) - max(new[0], other[0]) > 1:
            return False
    return True

"""Finds the drawings and photos inside a scanned page, which is one large picture."""

import io
import threading
from typing import NamedTuple

import numpy as np
from PIL import Image

_WIDTH = 1000  # pages are compared at this width, in pixels
_CELL = 8
_BLOCK = 40
# A large page takes a lot of memory for a moment.
_one_at_a_time = threading.Lock()


class Area(NamedTuple):
    """Shares of the width and height of the page."""

    left: float
    top: float
    right: float
    bottom: float


def _surface(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    return np.stack([np.ones_like(y), y, x, y * y, x * x, x * y], -1)


def _paper(page: np.ndarray) -> np.ndarray:
    """The color of the paper in each cell: a photographed page is unevenly lit."""
    rows, columns = page.shape[0] // _BLOCK, page.shape[1] // _BLOCK
    blocks = page[: rows * _BLOCK, : columns * _BLOCK]
    blocks = blocks.reshape(rows, _BLOCK, columns, _BLOCK, 3).transpose(0, 2, 1, 3, 4)
    bright = np.percentile(blocks.reshape(rows * columns, -1, 3), 80, axis=1)
    y, x = np.mgrid[0:rows, 0:columns]
    places = _surface(
        (y.ravel() + 0.5) * _BLOCK / page.shape[0] - 0.5,
        (x.ravel() + 0.5) * _BLOCK / page.shape[1] - 0.5,
    )
    level = bright.max(1)
    kept = level >= np.percentile(level, 40)
    for _ in range(8):  # leave out the blocks that a picture covers
        fitted = places @ np.linalg.lstsq(places[kept], level[kept], rcond=None)[0]
        kept = (level - fitted > -12) & (level - fitted < 40)
        if kept.sum() < 30:
            kept = level >= np.percentile(level, 60)
            break
    colors = np.linalg.lstsq(places[kept], bright[kept], rcond=None)[0]
    y, x = np.mgrid[0 : page.shape[0] // _CELL, 0 : page.shape[1] // _CELL]
    return (
        _surface((y + 0.5) * _CELL / page.shape[0] - 0.5, (x + 0.5) * _CELL / page.shape[1] - 0.5)
        @ colors
    )


def _grown(cells: np.ndarray) -> np.ndarray:
    around, grown = np.pad(cells, 1), np.zeros_like(cells)
    for dy in range(3):
        for dx in range(3):
            grown |= around[dy : dy + cells.shape[0], dx : dx + cells.shape[1]]
    return grown


def _groups(cells: np.ndarray):
    """The box around each group of connected cells: top, left, bottom, right."""
    left_over = cells.copy()
    for start in zip(*np.nonzero(cells)):
        if not left_over[start]:
            continue
        left_over[start] = False
        waiting, ys, xs = [start], [], []
        while waiting:
            y, x = waiting.pop()
            ys.append(y)
            xs.append(x)
            for near in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                inside = 0 <= near[0] < cells.shape[0] and 0 <= near[1] < cells.shape[1]
                if inside and left_over[near]:
                    left_over[near] = False
                    waiting.append(near)
        yield min(ys), min(xs), max(ys) + 1, max(xs) + 1


def find_pictures(page: Image.Image, words: list[dict]) -> list[Area]:
    """The areas of a page that are neither paper nor text. *words* come from OCR."""
    scale = _WIDTH / page.width
    height = round(page.height * scale) // _CELL * _CELL
    if height < 5 * _BLOCK or page.height > 4 * page.width:
        return []
    small = np.asarray(page.convert("RGB").resize((_WIDTH, height)))
    paper = np.clip(_paper(small), 0, 255).astype(np.int16)
    ink = np.zeros((height, _WIDTH), bool)
    for color in range(3):  # one at a time, to hold less in memory
        light = paper[..., color].repeat(_CELL, 0).repeat(_CELL, 1)
        ink |= np.abs(small[..., color] - light) > 45
    written = np.zeros(ink.shape, bool)
    for box, sure in {(tuple(word["box"]), word["confidence"] >= 30) for word in words}:
        if sure:
            left, top, width, tall = (value * scale for value in box)
            written[
                max(0, int(top) - 3) : int(top + tall) + 4,
                max(0, int(left) - 3) : int(left + width) + 4,
            ] = True

    def share(pixels: np.ndarray) -> np.ndarray:
        return pixels.reshape(height // _CELL, _CELL, _WIDTH // _CELL, _CELL).mean((1, 3))

    text, drawn = share(written), share(ink & ~written) > 0.1
    gray = small.mean(2, dtype=np.float32)
    down = np.abs(np.diff(gray, axis=0, append=gray[-1:])) > 12
    across = np.abs(np.diff(gray, axis=1, append=gray[:, -1:])) > 12
    steps = (down.astype(np.uint8) + across) / np.float32(2)
    found = []
    for top, left, bottom, right in _groups(_grown(drawn)):
        top, left, bottom, right = top + 1, left + 1, bottom - 1, right - 1
        tall, wide = bottom - top, right - left
        if min(tall, wide) < 11 or tall * wide < 200 or tall * wide > 0.8 * drawn.size:
            continue
        cells = np.s_[top:bottom, left:right]
        filled = drawn[cells].mean()
        # A text box has its words already. A shadow lies along the edge.
        at_edge = min(top, left) <= 2 or bottom >= drawn.shape[0] - 2 or right >= drawn.shape[1] - 2
        if text[cells].mean() > 0.18 or filled < 0.12 or (at_edge and filled < 0.8):
            continue
        # A colored box is smooth, a picture has edges all over.
        pixels = np.s_[top * _CELL : bottom * _CELL, left * _CELL : right * _CELL]
        plain = ~written[pixels]
        if not plain.any() or steps[pixels][plain].mean() < 0.03:
            continue
        found.append(
            Area(
                left / drawn.shape[1],
                top / drawn.shape[0],
                right / drawn.shape[1],
                bottom / drawn.shape[0],
            )
        )
    return found


def cut_pictures(data: bytes, words: list[dict]) -> list[bytes]:
    """The drawings and photos of a scanned page, as JPEG files."""
    with _one_at_a_time, Image.open(io.BytesIO(data)) as page:
        page = page.convert("RGB")
        areas = find_pictures(page, words)
    cut = []
    for area in areas:
        # A little more than what was found: the labels of a drawing stand around it.
        box = (
            max(0, area.left - 0.015) * page.width,
            max(0, area.top - 0.01) * page.height,
            min(1, area.right + 0.015) * page.width,
            min(1, area.bottom + 0.01) * page.height,
        )
        out = io.BytesIO()
        page.crop(tuple(round(side) for side in box)).save(out, "JPEG", quality=88)
        cut.append(out.getvalue())
    return cut

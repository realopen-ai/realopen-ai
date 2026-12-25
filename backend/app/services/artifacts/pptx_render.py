"""Draw parsed slides with python-pptx.

Every slide starts from the Blank layout of the bundled default file and is
drawn with explicit shapes, so nothing is inherited from a template and the
deck looks the same in PowerPoint, Google Slides and LibreOffice. Text is
sized to fill its area without leaving it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from app.services.artifacts.excel_translate import is_arabic, request_language
from app.services.artifacts.file_details import set_file_details
from app.services.artifacts.pptx_slides import (
    COVER_TEXT,
    Slide,
    _WEIRD_WS_RE,
    _XML_INVALID_RE,
    _deck_end,
    _is_closing_slide,
    _is_sources_slide,
    _sanitize_point,
    _sanitize_text,
    point_level,
)

# ── Colour helpers ────────────────────────────────────────────────────


def _hex(s: str) -> RGBColor:
    s = s.lstrip("#")
    return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _to_int(c: RGBColor) -> int:
    return (int(c[0]) << 16) | (int(c[1]) << 8) | int(c[2])


def _luminance(c: RGBColor) -> float:
    """Relative luminance in [0, 1] (ITU-R BT.601 approximation)."""
    return (0.299 * int(c[0]) + 0.587 * int(c[1]) + 0.114 * int(c[2])) / 255.0


def _blend(c1: RGBColor, c2: RGBColor, t: float) -> RGBColor:
    """Blend *c1* over *c2* with ratio *t* ∈ [0,1] (t=0 → c2, t=1 → c1)."""
    t = max(0.0, min(1.0, t))
    return RGBColor(
        int(round(int(c1[0]) * t + int(c2[0]) * (1 - t))),
        int(round(int(c1[1]) * t + int(c2[1]) * (1 - t))),
        int(round(int(c1[2]) * t + int(c2[2]) * (1 - t))),
    )


def _is_dark(c: RGBColor) -> bool:
    return _luminance(c) < 0.45


def _contrast(c1: RGBColor, c2: RGBColor) -> float:
    """WCAG contrast ratio, from 1 to 21."""

    def light(color):
        parts = [int(part) / 255 for part in color]
        r, g, b = [
            p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts
        ]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(c1), light(c2)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _readable(color: RGBColor, background: RGBColor, ratio: float = 4.5) -> RGBColor:
    """*color*, moved toward black or white until it reads on *background*."""
    target = _hex("FFFFFF") if _contrast(_hex("FFFFFF"), background) >= 4.5 else _hex("000000")
    for step in range(11):
        candidate = _blend(target, color, step / 10)
        if _contrast(candidate, background) >= ratio:
            return candidate
    return target


# ── Themes ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ThemeSpec:
    """A rendering theme: palette, fonts and cover style."""

    name: str
    display_name: str
    bg: RGBColor  # slide background
    title: RGBColor  # heading text on bg
    body: RGBColor  # body text on bg
    muted: RGBColor  # secondary text (footers, slide numbers)
    accent: RGBColor  # primary accent
    accent2: RGBColor  # secondary accent
    on_accent: RGBColor  # text placed on accent surfaces
    title_font: str
    body_font: str
    # Cover art: "bars" | "circles" | "frame" | "block" | "rings" | "arches"
    decor: str = "bars"
    dark: bool = False  # background is dark
    cover: Optional[RGBColor] = None  # cover and closing background

    def surface(self) -> RGBColor:
        """Cards, panels and table headers."""
        return _blend(self.title, self.bg, 0.09 if self.dark else 0.05)

    def line(self) -> RGBColor:
        return _blend(self.title, self.bg, 0.16)

    def accent_text(self, background: Optional[RGBColor] = None) -> RGBColor:
        return _readable(self.accent, background or self.bg)

    def inverted(self) -> "ThemeSpec":
        """The same theme on its cover color, for covers and closing slides."""
        cover = self.cover or (self.bg if self.dark else _blend(self.accent, _hex("000000"), 0.45))
        ink = _hex("FFFFFF") if _is_dark(cover) else _hex("111111")
        return ThemeSpec(
            name=self.name,
            display_name=self.display_name,
            bg=cover,
            title=ink,
            body=_blend(ink, cover, 0.82),
            muted=_blend(ink, cover, 0.62),
            accent=self.accent,
            accent2=self.accent2,
            on_accent=self.on_accent,
            title_font=self.title_font,
            body_font=self.body_font,
            decor=self.decor,
            dark=_is_dark(cover),
            cover=cover,
        )


_BUILTIN_DESCRIPTIONS = {
    "corporate": "Clean white slides with a navy cover and blue accents",
    "modern": "Bold geometric cover in deep green and coral",
    "elegant": "Ivory slides with serif titles, aubergine and gold",
    "editorial": "Magazine style: black serif titles, white space and red",
    "midnight": "Dark slides with mint accents, for tech and product talks",
    "terracotta": "Warm cream slides with olive, clay and rounded arches",
}

BUILTIN_TAGS = {
    "corporate": ["business", "professional", "light"],
    "modern": ["geometric", "bold", "light"],
    "elegant": ["serif", "formal", "light"],
    "editorial": ["serif", "minimal", "light"],
    "midnight": ["tech", "product", "dark"],
    "terracotta": ["warm", "friendly", "light"],
}


BUILTIN_THEMES: dict[str, ThemeSpec] = {
    "corporate": ThemeSpec(
        name="corporate",
        display_name="Corporate",
        bg=_hex("FFFFFF"),
        title=_hex("0B1F3A"),
        body=_hex("33415C"),
        muted=_hex("5F6C84"),
        accent=_hex("2457F5"),
        accent2=_hex("19B5C9"),
        on_accent=_hex("FFFFFF"),
        title_font="Arial",
        body_font="Arial",
        decor="bars",
        cover=_hex("0B1F3A"),
    ),
    "modern": ThemeSpec(
        name="modern",
        display_name="Modern",
        bg=_hex("FFFFFF"),
        title=_hex("0E2B27"),
        body=_hex("354A46"),
        muted=_hex("5F726E"),
        accent=_hex("FF6B4A"),
        accent2=_hex("1FA58A"),
        on_accent=_hex("23120D"),
        title_font="Arial",
        body_font="Arial",
        decor="circles",
        cover=_hex("0E3B34"),
    ),
    "elegant": ThemeSpec(
        name="elegant",
        display_name="Elegant",
        bg=_hex("FBF8F2"),
        title=_hex("2A2035"),
        body=_hex("4B4257"),
        muted=_hex("746A80"),
        accent=_hex("C79A3B"),
        accent2=_hex("7D6A9C"),
        on_accent=_hex("2A2035"),
        title_font="Georgia",
        body_font="Georgia",
        decor="frame",
        cover=_hex("2A2035"),
    ),
    "editorial": ThemeSpec(
        name="editorial",
        display_name="Editorial",
        bg=_hex("FFFFFF"),
        title=_hex("141414"),
        body=_hex("3A3A3A"),
        muted=_hex("6B6B6B"),
        accent=_hex("D7263D"),
        accent2=_hex("141414"),
        on_accent=_hex("FFFFFF"),
        title_font="Georgia",
        body_font="Arial",
        decor="block",
        cover=_hex("F3F0EA"),
    ),
    "midnight": ThemeSpec(
        name="midnight",
        display_name="Midnight",
        bg=_hex("0F1319"),
        title=_hex("F4F7FA"),
        body=_hex("BAC4D0"),
        muted=_hex("8793A1"),
        accent=_hex("5EE6B5"),
        accent2=_hex("6F7DFF"),
        on_accent=_hex("0F1319"),
        title_font="Arial",
        body_font="Arial",
        decor="rings",
        dark=True,
        cover=_hex("0F1319"),
    ),
    "terracotta": ThemeSpec(
        name="terracotta",
        display_name="Terracotta",
        bg=_hex("FCF7F0"),
        title=_hex("33271F"),
        body=_hex("54463C"),
        muted=_hex("7A6A5E"),
        accent=_hex("C2542D"),
        accent2=_hex("E3B778"),
        on_accent=_hex("FFFFFF"),
        title_font="Georgia",
        body_font="Arial",
        decor="arches",
        cover=_hex("2F4238"),
    ),
}


def _builtin_theme_catalog() -> list[tuple[str, str]]:
    """(slug, description) of each built-in theme."""
    return [
        (theme.name, f"{theme.display_name} — {_BUILTIN_DESCRIPTIONS[theme.name]}")
        for theme in BUILTIN_THEMES.values()
    ]


# ── Canvas: 13.333in × 7.5in ──────────────────────────────────────────

_SLIDE_W = Emu(12192000)
_SLIDE_H = Emu(6858000)
_MARGIN = Inches(0.8)
_CODE_FONT = "Courier New"


@dataclass(frozen=True)
class Area:
    """A rectangle in inches."""

    x: float
    y: float
    w: float
    h: float

    def columns(self, count: int, gap: float = 0.35) -> list["Area"]:
        width = (self.w - gap * (count - 1)) / count
        return [
            Area(self.x + index * (width + gap), self.y, width, self.h)
            for index in range(count)
        ]

    def rows(self, count: int, gap: float = 0.3) -> list["Area"]:
        height = (self.h - gap * (count - 1)) / count
        return [
            Area(self.x, self.y + index * (height + gap), self.w, height)
            for index in range(count)
        ]

    def emu(self):
        return Inches(self.x), Inches(self.y), Inches(self.w), Inches(self.h)


_CONTENT = Area(0.8, 1.95, 11.73, 4.6)


def _blank_layout(prs):
    """The Blank layout of the pristine default template (no content placeholders)."""
    for layout in prs.slide_layouts:
        if layout.name and layout.name.lower() == "blank":
            return layout
    # Robust fallback: first layout with no title/body/object placeholders.
    for layout in prs.slide_layouts:
        content_types = {
            "TITLE (1)",
            "CENTER_TITLE (3)",
            "OBJECT (7)",
            "BODY (2)",
            "SUBTITLE (4)",
        }
        if not any(
            str(ph.placeholder_format.type) in content_types
            for ph in layout.placeholders
        ):
            return layout
    return prs.slide_layouts[6]


# ── Text fitting ──────────────────────────────────────────────────────


# Arabic letters differ more in width than Latin ones. Vowel marks take no room.
_ARABIC_WIDTHS = {
    **dict.fromkeys("سشصض", 1.0),
    **dict.fromkeys("اأإآلدذرزوؤ", 0.4),
    **dict.fromkeys(map(chr, range(0x064B, 0x0653)), 0.0),
}


def _text_width(text: str, size: float, bold: bool = False) -> float:
    """Estimated width in inches, slightly generous on purpose."""
    units = sum(
        _ARABIC_WIDTHS.get(char, 0.64) if "\u0620" <= char <= "\u0652" else 1.0 if ord(char) > 0x2E7F else 0.3 if char in " .,:;'|!ilj()[]" else 0.62
        if char.isupper() or char in "mwMW%@" else 0.53
        for char in text
    )
    return units * size / 72 * (1.07 if bold else 1.0)


def _line_count(text: str, size: float, width: float, bold: bool = False) -> int:
    """Lines *text* takes when wrapped at word boundaries."""
    total = 0
    for paragraph in text.split("\n"):
        lines, used = 1, 0.0
        for word in paragraph.split(" "):
            length = _text_width(word + " ", size, bold)
            if used and used + length > width:
                lines, used = lines + 1, 0.0
            if length > width:  # an unbreakable word, such as a URL
                extra = math.ceil(length / width) - 1
                lines, length = lines + extra, length - extra * width
            used += length
        total += lines
    return total


# Sub-points are smaller, closer to the line above, and start further in.
_SUB_SIZE = 0.88
_SUB_GAP = 0.4
_SUB_INDENT = 1.25  # em per level


def _point_size(text: str, size: float) -> float:
    """Font size of a bullet in a list whose main points have *size*."""
    return max(8, round(size * _SUB_SIZE ** point_level(text))) if point_level(text) else size


def _point_width(text: str, size: float, width: float) -> float:
    return width - point_level(text) * _SUB_INDENT * size / 72


def _gap_before(text: str, size: float, gap: float) -> float:
    """Space in points between a bullet and the one above it."""
    return size * gap * (_SUB_GAP if point_level(text) else 1)


def _text_height(texts, size, width, *, gap=0.0, bold=False) -> float:
    points = sum(
        _line_count(text, _point_size(text, size), _point_width(text, size, width), bold)
        * _point_size(text, size) * 1.2
        for text in texts
    )
    return (points + sum(_gap_before(text, size, gap) for text in texts[1:])) / 72


def _fit(texts, width, height, sizes, *, gap=0.0, bold=False) -> float:
    """The largest of *sizes* (descending) at which *texts* fit the area."""
    word = max((word for text in texts for word in text.split()), key=len, default="")
    if _text_width(word, sizes[-1], bold) <= width:
        # Never break a word that a smaller size keeps whole.
        sizes = [size for size in sizes if _text_width(word, size, bold) <= width]
    for size in sizes:
        if _text_height(texts, size, width, gap=gap, bold=bold) <= height:
            return size
    return sizes[-1]


# ── Shapes and text ───────────────────────────────────────────────────


def _set_bg(slide, color: RGBColor) -> None:
    """Slide background via the supported high-level API (schema-safe)."""
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_shape(slide, kind, area: Area, color: Optional[RGBColor], line=None):
    """A flat shape, without the default theme's outline and shadow."""
    shape = slide.shapes.add_shape(kind, *area.emu())
    style = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)
    if color is None:
        shape.fill.background()
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = color
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    return shape


def _add_rect(slide, area: Area, color, line=None):
    return _add_shape(slide, MSO_SHAPE.RECTANGLE, area, color, line)


def _add_card(slide, area: Area, color):
    card = _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, area, color)
    card.adjustments[0] = min(0.5, 0.1 / min(area.w, area.h))  # a constant radius
    return card


def _setup_frame(frame, *, anchor="top", margin=0.0, wrap=True) -> None:
    frame.word_wrap = wrap
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = {
        "top": MSO_ANCHOR.TOP,
        "middle": MSO_ANCHOR.MIDDLE,
        "bottom": MSO_ANCHOR.BOTTOM,
    }[anchor]


def _add_run(paragraph, text, *, size, color, font, bold=False, italic=False):
    run = paragraph.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    run.font.name = font
    return run


def _add_text(
    slide,
    x,
    y,
    w,
    h,
    text: str,
    *,
    size: float,
    color: RGBColor,
    font: str,
    bold: bool = False,
    align: str = "left",
    anchor: str = "top",
    line_spacing: Optional[float] = None,
    italic: bool = False,
):
    """Add a single-paragraph textbox. Returns the textbox shape."""
    box = slide.shapes.add_textbox(x, y, w, h)
    _setup_frame(box.text_frame, anchor=anchor)
    paragraph = box.text_frame.paragraphs[0]
    paragraph.alignment = {
        "left": PP_ALIGN.LEFT,
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
    }[align]
    if line_spacing:
        paragraph.line_spacing = line_spacing
    _add_run(
        paragraph, text, size=size, color=color, font=font, bold=bold, italic=italic
    )
    return box


def _bullet_style(paragraph, size, color: RGBColor, numbered=False, level=0) -> None:
    """A real list bullet with a hanging indent, so wrapped lines align."""
    properties = paragraph._p.get_or_add_pPr()
    indent = int(Pt(size) * (1.7 if numbered else 1.15))
    margin = indent
    if level:
        # Under the text of the main point. Its numbers go on after the level.
        properties.set("lvl", str(level))
        margin += int(Pt(size) * _SUB_INDENT) * level
        indent, numbered = int(Pt(size)), False
    properties.set("marL", str(margin))
    properties.set("indent", str(-indent))
    for tag in ("a:buClr", "a:buFont", "a:buChar", "a:buAutoNum"):
        for old in properties.findall(qn(tag)):
            properties.remove(old)
    bullet_color = properties.makeelement(qn("a:buClr"), {})
    bullet_color.append(
        bullet_color.makeelement(qn("a:srgbClr"), {"val": str(color)})
    )
    if numbered:
        marks = [properties.makeelement(qn("a:buAutoNum"), {"type": "arabicPeriod"})]
    else:
        marks = [
            properties.makeelement(qn("a:buFont"), {"typeface": "Arial"}),
            properties.makeelement(qn("a:buChar"), {"char": "–" if level else "•"}),
        ]
    properties.extend([bullet_color, *marks])


_LABEL_RE = re.compile(r"^([^:]{2,38}):\s+(\S.*)$")
_URL_RE = re.compile(r"https?://[^\s)]+")


def _labelled(text: str) -> Optional[tuple[str, str]]:
    match = _LABEL_RE.match(text)
    return (match[1], match[2]) if match else None


_LIST_SIZES = (26, 24, 22, 20, 18, 16, 14, 12, 11, 10)
_LIST_GAP = 0.75


def _draw_list(
    slide,
    area: Area,
    items,
    theme: ThemeSpec,
    *,
    sizes=_LIST_SIZES,
    anchor="top",
    numbered=False,
    links=False,
) -> None:
    gap = _LIST_GAP
    size = _fit(items, area.w - 0.5, area.h, sizes, gap=gap)
    box = slide.shapes.add_textbox(*area.emu())
    frame = box.text_frame
    _setup_frame(frame, anchor=anchor)
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.line_spacing = 1.05
        if index < len(items) - 1:
            paragraph.space_after = Pt(_gap_before(items[index + 1], size, gap))
        _bullet_style(paragraph, size, theme.accent_text(), numbered, point_level(item))
        style = {"size": _point_size(item, size), "font": theme.body_font}
        label = None if links else _labelled(item)
        if label:
            _add_run(
                paragraph, label[0] + ": ", color=theme.title, bold=True, **style
            )
            _add_run(paragraph, label[1], color=theme.body, **style)
            continue
        run = _add_run(paragraph, item, color=theme.body, **style)
        url = _URL_RE.search(item) if links else None
        if url:
            run.hyperlink.address = url[0].rstrip(".,;")


def _draw_wide_list(slide, area: Area, items, theme: ThemeSpec) -> None:
    """A list across the slide, in two columns when one would be tiny or too tall."""
    single = _fit(items, area.w - 0.5, area.h, _LIST_SIZES, gap=_LIST_GAP)
    if single < 16:
        left, right = area.columns(2, gap=0.5)
        cut = _halves(items, left.w - 0.5)
        halves = [items[:cut], items[cut:]] if cut else [items]
        size = min(_fit(half, left.w - 0.5, area.h, _LIST_SIZES, gap=_LIST_GAP) for half in halves)
        tallest = max(_text_height(half, size, left.w - 0.5, gap=_LIST_GAP) for half in halves)
        whole = _text_height(items, single, area.w - 0.5, gap=_LIST_GAP)
        if cut and (size > single + 1 or tallest < whole > area.h):
            for place, half in zip((left, right), halves):
                _draw_list(slide, place, half, theme, sizes=(size,))
            return
    _draw_list(slide, area, items, theme)


# ── Slide parts ───────────────────────────────────────────────────────


def _draw_cards(slide, area: Area, cards, theme: ThemeSpec) -> None:
    """(heading, texts) cards: one row up to three, otherwise two rows."""
    count = len(cards)
    if count <= 3:
        areas = area.columns(count)
    else:
        top, bottom = area.rows(2)
        first = math.ceil(count / 2)
        areas = [*top.columns(first), *bottom.columns(first)][:count]
    pad = min(0.3, areas[0].h * 0.12)
    width = min(item.w for item in areas) - 2 * pad
    height = areas[0].h - 2 * pad
    # One size for every card, so the slide reads as a set.
    longest = max((card[0] for card in cards), key=len)
    heading = _fit(
        [longest], width, min(0.8, height * 0.3), (28, 26, 24, 22, 20, 18, 16, 14, 12), bold=True
    )
    sizes = (24, 22, 20, 18, 16, 14, 12, 11, 10, 9)
    # Only lists need room for a bullet.
    text_width = width - (0.35 if any(len(texts) > 1 for _, texts in cards) else 0.05)
    # A large heading must not leave its text tiny.
    for heading in [size for size in (28, 26, 24, 22, 20, 18, 16, 14, 12) if size <= heading]:
        heading_space = 0.15 + max(
            _text_height([card[0]], heading, width, bold=True) for card in cards
        )
        size = min(
            _fit(texts or [""], text_width, height - heading_space, sizes, gap=0.45)
            for _, texts in cards
        )
        if heading <= 1.4 * size:
            break
    if count <= 3:
        # A single row ends with its text instead of leaving tall empty cards.
        needed = heading_space + max(
            _text_height(texts or [""], size, text_width, gap=0.45)
            for _, texts in cards
        )
        areas = [
            Area(item.x, item.y, item.w, min(item.h, max(min(3.2, item.h), needed + 2 * pad + 0.2)))
            for item in areas
        ]
    surface = theme.surface()
    for place, (title, texts) in zip(areas, cards):
        frame = _add_card(slide, place, surface).text_frame
        _setup_frame(frame, margin=pad)
        paragraph = frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.space_after = Pt(8)
        _add_run(
            paragraph,
            title,
            size=heading,
            color=theme.accent_text(surface),
            font=theme.title_font,
            bold=True,
        )
        for text, following in zip(texts, [*texts[1:], ""]):
            paragraph = frame.add_paragraph()
            paragraph.alignment = PP_ALIGN.LEFT
            paragraph.line_spacing = 1.05
            paragraph.space_after = Pt(_gap_before(following, size, 0.45))
            if len(texts) > 1:
                _bullet_style(paragraph, size, theme.accent_text(surface), level=point_level(text))
            _add_run(
                paragraph,
                text,
                size=_point_size(text, size),
                color=theme.body,
                font=theme.body_font,
            )


def _draw_figures(slide, area: Area, figures, theme: ThemeSpec) -> None:
    """Large numbers side by side, each with a short explanation."""
    places = area.columns(len(figures), gap=0.6)
    width = places[0].w
    size = next(
        (
            size
            for size in (88, 80, 72, 64, 54, 48, 40, 32, 24)
            if all(_text_width(value, size, True) <= width for value, _ in figures)
        ),
        20,
    )
    label = _fit(
        [max((text for _, text in figures), key=len)], width, 1.7, (22, 20, 18, 16, 14, 12, 10)
    )
    for place, (value, text) in zip(places, figures):
        _add_rect(slide, Area(place.x, place.y + 0.35, place.w, 0.02), theme.line())
        _add_text(
            slide,
            *Area(place.x, place.y + 0.6, place.w, 1.5).emu(),
            value,
            size=size,
            color=theme.accent_text(),
            font=theme.title_font,
            bold=True,
            anchor="bottom",
        )
        _add_text(
            slide,
            *Area(place.x, place.y + 2.3, place.w, 1.8).emu(),
            text,
            size=label,
            color=theme.body,
            font=theme.body_font,
            line_spacing=1.05,
        )


_NUMBER_RE = re.compile(r"^[~<>+−±≈$€£¥-]?\s?\d[\d.,\s]*\s?[%\w€$£¥]{0,4}$")


def _table_layout(rows, area: Area):
    """The font size, column widths and row heights of a table in *area*."""
    count = len(rows[0])
    # Share the width by content, without starving short columns.
    weights = [
        min(40, max(8, max(len(row[index]) for row in rows))) for index in range(count)
    ]
    widths = [area.w * weight / sum(weights) for weight in weights]

    def row_heights(size):
        return [
            max(_line_count(cell, size, width - 0.3, line == 0) for cell, width in zip(row, widths))
            * size * 1.2 / 72 + size * 0.9 / 72
            for line, row in enumerate(rows)
        ]

    sizes = (20, 18, 16, 14, 12, 11, 10, 9, 8)
    size = next((size for size in sizes if sum(row_heights(size)) <= area.h), sizes[-1])
    return size, widths, row_heights(size)


def _draw_table(slide, area: Area, rows, theme: ThemeSpec) -> None:
    """A native, editable table with one header row."""
    count = max(len(row) for row in rows)
    rows = [[*row, *[""] * (count - len(row))] for row in rows]
    size, widths, heights = _table_layout(rows, area)
    if size < 12 and count <= 4 and len(rows) > 9 and area.w > 8:
        # A long, narrow table goes on beside itself, under the same header.
        middle = len(rows) // 2 + 1
        halves = [rows[:middle], [rows[0], *rows[middle:]]]
        places = area.columns(2, gap=0.5)
        if min(_table_layout(half, places[0])[0] for half in halves) > size:
            for half, place in zip(halves, places):
                _draw_table(slide, place, half, theme)
            return
    # Let the rows breathe when there is room, up to 1.5 times their height.
    stretch = max(1.0, min(1.5, area.h / sum(heights)))
    heights = [height * stretch for height in heights]
    place = Area(area.x, area.y, area.w, sum(heights))
    table = slide.shapes.add_table(len(rows), count, *place.emu()).table
    style = table._tbl.tblPr.find(qn("a:tableStyleId"))
    if style is not None:
        style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # no style, no grid
    table.horz_banding = False
    for column, width in zip(table.columns, widths):
        column.width = Inches(width)
    for row, height in zip(table.rows, heights):
        row.height = Inches(height)
    numeric = [
        len(rows) > 1
        and all(_NUMBER_RE.match(row[index]) for row in rows[1:] if row[index])
        and any(row[index] for row in rows[1:])
        for index in range(count)
    ]
    for line, row in enumerate(rows):
        for index, text in enumerate(row):
            cell = table.cell(line, index)
            header = line == 0
            cell.fill.solid()
            cell.fill.fore_color.rgb = (
                theme.inverted().bg
                if header
                else theme.surface() if line % 2 == 0 else theme.bg
            )
            cell.margin_left = cell.margin_right = Inches(0.15)
            cell.margin_top = cell.margin_bottom = Pt(size * 0.3)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            paragraph = cell.text_frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.RIGHT if numeric[index] else PP_ALIGN.LEFT
            _add_run(
                paragraph,
                text,
                size=size,
                color=theme.inverted().title if header else theme.body,
                font=theme.body_font,
                bold=header,
            )


def _draw_code(slide, area: Area, code: str, theme: ThemeSpec) -> None:
    lines = code.expandtabs(4).strip("\n").split("\n")
    pad = 0.3
    longest = max(len(line) for line in lines)
    size = next(
        (
            size
            for size in (20, 18, 16, 14, 12, 11, 10, 9, 8)
            # Every Courier New character is 0.6 em wide.
            if longest * 0.6 * size / 72 <= area.w - 2 * pad
            and len(lines) * size * 1.2 / 72 <= area.h - 2 * pad
        ),
        8,
    )
    height = min(area.h, max(1.2, len(lines) * size * 1.25 / 72 + 2 * pad))
    color = _hex("14181F") if not theme.dark else _blend(_hex("000000"), theme.bg, 0.45)
    frame = _add_card(
        slide, Area(area.x, area.y, area.w, height), color
    ).text_frame
    _setup_frame(frame, margin=pad, anchor="middle")
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = PP_ALIGN.LEFT
        _add_run(
            paragraph, line, size=size, color=_hex("E6EAF2"), font=_CODE_FONT
        )


# ── Slides ────────────────────────────────────────────────────────────


def _draw_cover_art(slide, theme: ThemeSpec) -> float:
    """Decorate a cover. Returns the width left for text, in inches."""
    if theme.decor == "frame":
        _add_rect(slide, Area(0.45, 0.45, 12.43, 6.6), None, line=theme.accent)
        return 10.4
    if theme.decor == "circles":
        # Geometric tiles: circles and squares on a 2 × 3 grid.
        soft = _blend(theme.title, theme.bg, 0.12)
        tiles = [
            (0, 0, soft, theme.accent),
            (1, 0, theme.accent2, None),
            (0, 1, theme.accent, theme.bg),
            (1, 1, soft, theme.title),
            (0, 2, None, theme.accent2),
            (1, 2, theme.title, theme.accent),
        ]
        for column, row, square, circle in tiles:
            tile = Area(8.333 + column * 2.5, row * 2.5, 2.5, 2.5)
            if square is not None:
                _add_rect(slide, tile, square)
            if circle is not None:
                inner = Area(tile.x + 0.35, tile.y + 0.35, 1.8, 1.8)
                _add_shape(slide, MSO_SHAPE.OVAL, inner, circle)
        return 7.0
    if theme.decor == "block":
        _add_rect(slide, Area(11.2, 0, 2.133, 7.5), theme.accent)
        _add_rect(slide, Area(0.8, 0.8, 9.6, 0.05), theme.title)
        return 9.6
    if theme.decor == "rings":
        for index, size in enumerate((6.2, 4.9, 3.6, 2.3)):
            place = Area(10.0 - size / 2, 3.75 - size / 2, size, size)
            color = _blend(theme.accent2, theme.accent, index / 3)
            ring = _add_shape(slide, MSO_SHAPE.OVAL, place, None, line=color)
            ring.line.width = Pt(2.5)
        _add_shape(slide, MSO_SHAPE.OVAL, Area(9.5, 3.25, 1.0, 1.0), theme.accent)
        return 5.7
    if theme.decor == "arches":
        cream = _hex("F6E7D3")
        for x, width, height, color in (
            (8.5, 4.2, 6.4, theme.accent),
            (9.1, 3.0, 5.0, theme.accent2),
            (9.7, 1.8, 3.6, cream),
        ):
            arch = _add_shape(
                slide,
                MSO_SHAPE.ROUND_2_SAME_RECTANGLE,
                Area(x, 7.5 - height, width, height),
                color,
            )
            arch.adjustments[0] = 0.5
        return 7.1
    # Rising bars along the right edge.
    colors = [
        _blend(theme.accent, theme.bg, 0.35),
        _blend(theme.accent, theme.bg, 0.65),
        theme.accent,
        theme.accent2,
    ]
    for index, (height, color) in enumerate(zip((2.2, 3.7, 5.4, 7.5), colors)):
        _add_rect(slide, Area(9.733 + index * 0.9, 7.5 - height, 0.9, height), color)
    return 8.4


def _draw_title_slide(
    slide, sd: Slide, theme: ThemeSpec, topic: str, closing: bool = False
) -> None:
    """Cover, or a closing slide without content: one large statement."""
    theme = theme.inverted()
    _set_bg(slide, theme.bg)
    width = _draw_cover_art(slide, theme)
    title = _sanitize_text(sd.title) or ("Thank You" if closing else topic)
    subtitle = _sanitize_text(" · ".join(filter(None, [sd.lead, *sd.bullets])))
    size = _fit([title], width, 2.7, (60, 54, 48, 44, 40, 36, 32, 28, 24), bold=True)
    centered = theme.decor == "frame"
    x = (13.333 - width) / 2 if centered else 0.8
    align = "center" if centered else "left"
    # The title grows upward from the middle, the subtitle follows below it.
    _add_text(
        slide,
        *Area(x, 1.35, width, 2.9).emu(),
        title,
        size=size,
        color=theme.title,
        font=theme.title_font,
        bold=True,
        align=align,
        anchor="bottom",
        line_spacing=0.98,
    )
    rule = Area((13.333 - 1.2) / 2 if centered else x, 4.52, 1.2, 0.06)
    _add_rect(slide, rule, theme.accent)
    if subtitle:
        _add_text(
            slide,
            *Area(x, 4.85, width, 1.5).emu(),
            subtitle,
            size=_fit([subtitle], width, 1.4, (22, 20, 18, 16, 14, 12)),
            color=theme.body,
            font=theme.body_font,
            align=align,
            line_spacing=1.1,
        )


def _draw_section_slide(slide, sd: Slide, theme: ThemeSpec, number: int) -> None:
    """Section divider: accent background with a large number."""
    _set_bg(slide, theme.accent)
    ink = _readable(theme.on_accent, theme.accent)
    title = _sanitize_text(sd.title) or "Section"
    _add_text(
        slide,
        *Area(0.8, 0.7, 4, 1.4).emu(),
        f"{number:02d}",
        size=60,
        color=ink,
        font=theme.title_font,
        bold=True,
    )
    _add_text(
        slide,
        *Area(0.8, 3.4, 10.6, 3.2).emu(),
        title,
        size=_fit([title], 10.6, 3.0, (60, 54, 48, 40, 36, 32, 28), bold=True),
        color=ink,
        font=theme.title_font,
        bold=True,
        anchor="bottom",
        line_spacing=0.98,
    )


def _draw_heading(
    slide, title: str, theme: ThemeSpec, section: str = "", lead: str = ""
) -> Area:
    """Title above the content. Returns the area left for the content."""
    if section:
        _add_text(
            slide,
            *Area(0.8, 0.45, 11.73, 0.3).emu(),
            section,
            size=13,
            color=theme.accent_text(),
            font=theme.body_font,
            bold=True,
        )
    if title:
        _add_text(
            slide,
            *Area(0.8, 0.78, 11.73, 1.0).emu(),
            title,
            size=_fit([title], 11.73, 0.95, (34, 32, 30, 28, 26, 24, 22, 20, 18), bold=True),
            color=theme.title,
            font=theme.title_font,
            bold=True,
        )
    if not lead:
        return _CONTENT
    size = _fit([lead], _CONTENT.w, 0.65, (20, 18, 16, 14, 12, 11, 10))
    height = _text_height([lead], size, _CONTENT.w) + 0.1
    place = Area(_CONTENT.x, _CONTENT.y - 0.1, _CONTENT.w, height)
    _add_text(slide, *place.emu(), lead, size=size, color=theme.body, font=theme.body_font)
    used = height + 0.15
    return Area(_CONTENT.x, _CONTENT.y + used, _CONTENT.w, _CONTENT.h - used)


def _draw_split(
    slide, title, bullets, theme: ThemeSpec, section="", numbered=False, lead=""
):
    """Title on the left panel, large list on the right."""
    if not numbered:
        _add_rect(slide, Area(0, 0, 4.7, 7.5), theme.surface())
    panel = theme.bg if numbered else theme.surface()
    if section:
        _add_text(
            slide,
            *Area(0.8, 0.75, 3.5, 0.6).emu(),
            section,
            size=13,
            color=theme.accent_text(panel),
            font=theme.body_font,
            bold=True,
        )
    box = _add_text(
        slide,
        *Area(0.8, 1.4, 3.5, 4.7).emu(),
        title,
        size=_fit([title], 3.5, 2.8 if lead else 4.5, (36, 34, 32, 30, 28, 26, 24, 22, 20, 18), bold=True),
        color=theme.title,
        font=theme.title_font,
        bold=True,
        anchor="middle" if numbered else "top",
    )
    if lead:
        paragraph = box.text_frame.add_paragraph()
        paragraph.space_before = Pt(12)
        size = _fit([lead], 3.5, 1.6, (18, 16, 14, 12, 11, 10, 9))
        _add_run(paragraph, lead, size=size, color=theme.body, font=theme.body_font)
    _draw_list(
        slide,
        Area(5.4, 1.0, 7.1, 5.4),
        bullets,
        theme,
        anchor="middle",
        numbered=numbered,
    )


def _draw_content_slide(
    slide, sd: Slide, theme: ThemeSpec, *, section: str = "", closing: bool = False
) -> None:
    """Choose the layout that suits what the slide contains."""
    if closing and not sd.has_visuals:
        theme = theme.inverted()
    _set_bg(slide, theme.bg)
    title = _sanitize_text(sd.title)
    lead = _sanitize_text(sd.lead)
    bullets = [text for text in map(_sanitize_point, sd.bullets) if text]

    if closing and bullets and not sd.has_visuals:
        _draw_split(slide, title, bullets, theme, numbered=True, lead=lead)
        return
    if _is_sources_slide(sd) and not sd.has_visuals:
        area = _draw_heading(slide, title, theme, lead=lead)
        _draw_list(slide, area, bullets, theme, sizes=(16, 14, 12, 11, 10, 9, 8), links=True)
        return
    if sd.figures and not sd.has_visuals:
        area = _draw_heading(slide, title, theme, section, lead)
        figures = [(_sanitize_text(a), _sanitize_text(b)) for a, b in sd.figures]
        _draw_figures(slide, area, figures, theme)
        return
    if bullets and not sd.has_visuals:
        labels = [_labelled(text) for text in bullets]
        if 2 <= len(bullets) <= 6 and all(labels) and not sd.has_sub_points:
            area = _draw_heading(slide, title, theme, section, lead)
            _draw_cards(
                slide, area, [(a, [b[0].upper() + b[1:]]) for a, b in labels], theme
            )
        elif len(bullets) <= 5 and title:
            _draw_split(slide, title, bullets, theme, section, lead=lead)
        else:
            area = _draw_heading(slide, title, theme, section, lead)
            _draw_wide_list(slide, area, bullets, theme)
        return

    area = _draw_heading(slide, title, theme, section, lead)
    parts = []
    if sd.columns:
        cards = [
            (_sanitize_text(heading), [_sanitize_point(text) for text in texts])
            for heading, texts in sd.columns
        ]
        parts.append(lambda area: _draw_cards(slide, area, cards, theme))
    for rows in sd.tables:
        clean = [[_sanitize_text(cell) for cell in row] for row in rows]
        parts.append(lambda area, clean=clean: _draw_table(slide, area, clean, theme))
    for code in sd.code:
        # Keep the indentation, which _sanitize_text would collapse.
        clean_code = _XML_INVALID_RE.sub("", _WEIRD_WS_RE.sub(" ", code))
        parts.append(lambda area, text=clean_code: _draw_code(slide, area, text, theme))
    if not parts:
        return
    if bullets and len(parts) == 1 and not sd.columns:
        # Explanation on the left, the table or code on the right.
        _draw_list(slide, Area(area.x, area.y, 4.1, area.h), bullets, theme, sizes=(20, 18, 16, 14, 12, 11, 10, 9))
        area = Area(5.3, area.y, 7.23, area.h)
    elif bullets:
        height = min(1.6, _text_height(bullets, 16, area.w - 0.5, gap=0.75) + 0.1)
        _draw_list(slide, Area(area.x, area.y, area.w, height), bullets, theme, sizes=(16, 14, 12, 11, 10, 9, 8))
        area = Area(area.x, area.y + height + 0.2, area.w, area.h - height - 0.2)
    # Mixed slides are rare. Cards need more height than a table or code.
    gap = 0.25
    weights = [1.6 if sd.columns and index == 0 else 1.0 for index in range(len(parts))]
    unit = (area.h - gap * (len(parts) - 1)) / sum(weights)
    y = area.y
    for draw, weight in zip(parts, weights):
        draw(Area(area.x, y, area.w, weight * unit))
        y += weight * unit + gap


def _draw_footer(slide, theme: ThemeSpec, topic: str, page: int, total: int) -> None:
    """Deck name on the left, page number on the right."""
    label = _sanitize_text(topic)
    if len(label) > 60:
        label = label[:59].rstrip() + "…"
    style = {"size": 10, "color": theme.muted, "font": theme.body_font}
    if label:
        _add_text(slide, *Area(0.8, 6.95, 9, 0.3).emu(), label, **style)
    _add_text(
        slide, *Area(11.03, 6.95, 1.5, 0.3).emu(), f"{page} / {total}", align="right", **style
    )


def _draw_footnotes(slide, sd: Slide, theme: ThemeSpec, x: float, width: float) -> str:
    """Small notes above the footer. Returns them when they are too long to show whole."""
    texts = [text for text in map(_sanitize_text, sd.footnotes) if text]
    if not texts:
        return ""
    place = Area(x, 6.52, width, 0.4)
    sizes = (10, 9, 8)
    lines, whole = ["   ".join(texts)], ""
    if _text_height(lines, sizes[-1], width) > place.h:
        whole = "\n".join(texts)
        room = int(2 * width / (0.6 * sizes[-1] / 72) / len(texts)) - 4
        lines = [
            "   ".join(text if len(text) <= room else f"{text[:room].rstrip()}…" for text in texts)
        ]
    size = _fit(lines, width, place.h, sizes)
    _add_text(
        slide, *place.emu(), lines[0], size=size, color=theme.muted, font=theme.body_font,
        anchor="bottom",
    )
    return whole


def _set_notes(slide, notes: str) -> None:
    """Speaker notes via the supported high-level API."""
    notes = _sanitize_text(notes)
    if not notes:
        return
    frame = slide.notes_slide.notes_text_frame
    frame.text = notes
    for paragraph in frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(12)
            run.font.name = "Calibri"


def _set_office_theme(prs, theme: ThemeSpec) -> None:
    """Give the file the deck's palette, so new shapes and links match it."""
    from lxml import etree

    for rel in prs.slide_masters[0].part.rels.values():
        if not rel.reltype.endswith("/theme"):
            continue
        part = rel.target_part
        root = etree.fromstring(part.blob)
        link = theme.accent_text()
        dark, light = (theme.bg, theme.title) if theme.dark else (theme.title, theme.bg)
        colors = {
            "dk1": dark,
            "lt1": light,
            "accent1": theme.accent,
            "accent2": theme.accent2,
            "hlink": link,
            "folHlink": link,
        }
        scheme = root.find(f".//{qn('a:clrScheme')}")
        for name, color in colors.items():
            element = scheme.find(qn(f"a:{name}"))
            for child in list(element):
                element.remove(child)
            etree.SubElement(element, qn("a:srgbClr")).set("val", str(color))
        fonts = root.find(f".//{qn('a:fontScheme')}")
        for name, font in (("major", theme.title_font), ("minor", theme.body_font)):
            fonts.find(f"{qn(f'a:{name}Font')}/{qn('a:latin')}").set("typeface", font)
        part._blob = etree.tostring(
            root, xml_declaration=True, encoding="UTF-8", standalone=True
        )


def _reads_right_to_left(slides: list[Slide]) -> bool:
    """Whether most of the deck's text is in Arabic."""
    texts = [text for sd in slides for text in (sd.title, *sd.texts())]
    return request_language(" ".join(texts)) == "ar"


def _mirror(slide) -> None:
    """Turn a slide drawn from left to right into one read from the right."""
    for shape in slide.shapes:
        shape.left = _SLIDE_W - shape.left - shape.width
        if shape.has_table:
            # The columns themselves, as LibreOffice ignores the table's direction.
            table = shape.table._tbl
            for row in (table.tblGrid, *table.tr_lst):
                cells = [item for item in row if item.tag in (qn("a:gridCol"), qn("a:tc"))]
                for cell in cells:
                    row.insert(0, cell)
            frames = [cell.text_frame for cell in shape.table.iter_cells()]
        else:
            frames = [shape.text_frame] if shape.has_text_frame else []
        for paragraph in (paragraph for frame in frames for paragraph in frame.paragraphs):
            if any(run.font.name == _CODE_FONT for run in paragraph.runs):
                continue
            properties = paragraph._p.get_or_add_pPr()
            if paragraph.alignment != PP_ALIGN.CENTER:
                # The page number moves to the left. Digits in a table stay lined up.
                page = paragraph.alignment == PP_ALIGN.RIGHT and not shape.has_table
                paragraph.alignment = PP_ALIGN.LEFT if page else PP_ALIGN.RIGHT
            # "2 / 10" would be read as "10 / 2".
            if is_arabic(paragraph.text) or properties.get("marL"):
                properties.set("rtl", "1")


def _halves(items, width: float) -> int:
    """Where the second of two columns starts, without cutting a point from its sub-points."""
    starts = [n for n in range(1, len(items)) if not point_level(items[n])]

    def height(texts):
        return _text_height(texts, 12, width, gap=_LIST_GAP)

    return min(starts, key=lambda n: (max(height(items[:n]), height(items[n:])), -n), default=0)


def _list_fits(items, area: Area, size: float, columns: bool) -> bool:
    halves = [items]
    width = area.w - 0.5
    if columns and (cut := _halves(items, area.columns(2, gap=0.5)[0].w - 0.5)):
        halves, width = [items[:cut], items[cut:]], area.columns(2, gap=0.5)[0].w - 0.5
    return all(_text_height(half, size, width, gap=_LIST_GAP) <= area.h for half in halves)


def _table_fits(rows, area: Area, size: float) -> bool:
    count = max(map(len, rows))
    rows = [[*row, *[""] * (count - len(row))] for row in rows]

    def fits(rows, area):
        found, _, heights = _table_layout(rows, area)
        return found >= size and sum(heights) <= area.h

    if fits(rows, area):
        return True
    middle = len(rows) // 2 + 1
    return count <= 4 and len(rows) > 9 and area.w > 8 and all(
        fits(half, area.columns(2, gap=0.5)[0])
        for half in (rows[:middle], [rows[0], *rows[middle:]])
    )


def _chunks(items, starts, fits) -> list:
    """*items* in the fewest even parts that fit, each beginning at one of *starts*."""
    for count in range(2, len(starts) + 1):
        cuts = [starts[len(starts) * part // count] for part in range(count)]
        parts = [items[a:b] for a, b in zip(cuts, [*cuts[1:], len(items)])]
        if all(map(fits, parts)):
            return parts
    return [items]


def _continued(slides: list[Slide]) -> list[Slide]:
    """The deck, with lists and tables that no size fits on a slide going on to the next."""
    result = []
    end = _deck_end(slides)
    for index, sd in enumerate(slides):
        lead = _text_height([sd.lead], 20, _CONTENT.w) + 0.25 if sd.lead else 0
        area = Area(_CONTENT.x, _CONTENT.y, _CONTENT.w, _CONTENT.h - lead)
        parts: list[dict] = []
        if len(sd.tables) == 1 and not (sd.columns or sd.code):
            (rows,) = sd.tables
            place = Area(5.3, area.y, 7.23, area.h) if sd.bullets else area
            if len(rows) > 2 and not _table_fits(rows, place, 8):
                bodies = _chunks(
                    rows[1:],
                    range(len(rows) - 1),
                    lambda body: _table_fits([rows[0], *body], place, 11),
                )
                parts = [{"tables": [[rows[0], *body]]} for body in bodies]
        elif len(sd.bullets) > 6 and not sd.has_visuals:
            columns = not (_is_sources_slide(sd) or _is_closing_slide(sd, index, end))
            smallest = 8 if _is_sources_slide(sd) else 10
            if not _list_fits(sd.bullets, area, smallest, columns):
                starts = [
                    n for n, text in enumerate(sd.bullets) if n == 0 or not point_level(text)
                ]
                bodies = _chunks(
                    sd.bullets, starts, lambda body: _list_fits(body, area, 12, columns)
                )
                parts = [{"bullets": body} for body in bodies]
        if len(parts) < 2:
            result.append(sd)
            continue
        result.append(replace(sd, **parts[0]))
        for part in parts[1:]:
            rest = {"bullets": [], "lead": "", "notes": "", **part}
            result.append(replace(sd, **rest))
    return result


def _render_deck(
    slides: list[Slide], theme: ThemeSpec, topic: str, output_path: Path
) -> None:
    """Render the whole deck from the pristine python-pptx default."""
    from pptx import Presentation

    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H

    _set_office_theme(prs, theme)
    blank = _blank_layout(prs)
    total = len(slides)
    end = _deck_end(slides)
    deck_name = _sanitize_text(slides[0].title) if slides else ""
    if slides and slides[0].footnotes:
        deck_name = deck_name.rstrip("⁰¹²³⁴⁵⁶⁷⁸⁹, ")
    right_to_left = _reads_right_to_left(slides)
    section_no = 0
    section = ""

    for i, sd in enumerate(slides):
        slide = prs.slides.add_slide(blank)
        closing = _is_closing_slide(sd, i, end)

        # Covers have room for a short subtitle only. Never select one when
        # doing so would discard authored content (including after edits).
        length = sum(map(len, [sd.lead, *sd.bullets]))
        short = len(sd.bullets) <= 2 and length <= (160 if len(sd.bullets) > 1 else COVER_TEXT)
        if i == 0 and short and not sd.has_visuals:
            _draw_title_slide(slide, sd, theme, topic)
        elif sd.is_section and not sd.has_content:
            section_no += 1
            section = _sanitize_text(sd.title)
            _draw_section_slide(slide, sd, theme, section_no)
        elif closing and not sd.has_content:
            _draw_title_slide(slide, sd, theme, topic, closing=True)
        else:
            _draw_content_slide(slide, sd, theme, section=section, closing=closing)
            page_theme = theme.inverted() if closing and not sd.has_visuals else theme
            _draw_footer(slide, page_theme, deck_name or topic, i + 1, total)
        # Beside the panel or the art of a slide that has one.
        shapes = slide.shapes
        panel = len(shapes) > 0 and shapes[0].left == 0 and shapes[0].width == Inches(4.7)
        cover = i == 0 and short and not sd.has_visuals
        x, width = (5.4, 7.1) if panel else (0.8, 7.0) if cover else (0.8, 11.73)
        colors = theme.inverted() if cover or closing and not sd.has_visuals else theme
        if sd.is_section and not sd.has_content:
            colors = replace(theme, muted=_readable(theme.on_accent, theme.accent))
        too_long = _draw_footnotes(slide, sd, colors, x, width)
        if right_to_left:
            _mirror(slide)
        if sd.notes or too_long:
            _set_notes(slide, "\n".join(filter(None, [sd.notes, too_long])))

    # Atomic-ish save: write to a sibling temp file, then move over.
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    set_file_details(prs.core_properties, deck_name or topic)
    prs.save(str(tmp))
    tmp.replace(output_path)

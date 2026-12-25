"""
PowerPoint generation: the model writes slide Markdown, the app draws it.

- pptx_slides.py parses the Markdown, which is also what the editor saves.
- pptx_render.py holds the built-in themes and draws every layout.
- This module calls the model, resolves the theme and saves a clean file.

Drawing always starts from python-pptx's bundled default file, never from an
uploaded template. A template only provides colors and fonts, so a damaged or
unusual upload cannot break a deck. After saving, docProps/app.xml is brought
up to date and the Windows printer settings of the default file are removed,
because both can trigger PowerPoint's "repair" message.

LibreOffice is optional: it only renders thumbnails and PDF previews.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Optional

from pptx.dml.color import RGBColor

from app.config import settings
from app.services.chat.temporary import report_output_directory
from app.services.inference import model_prefs
from app.services.inference import providers
from app.services.artifacts.sources import capture_source
from app.services.artifacts.report_evidence import fit_evidence
from app.services.agent_runtime import settings as agent_settings
from app.services.agent_runtime.context_compactor import context_budget
from app.services.artifacts.pptx_render import (
    BUILTIN_THEMES,
    ThemeSpec,
    _blend,
    _builtin_theme_catalog,
    _continued,
    _hex,
    _is_dark,
    _luminance,
    _render_deck,
    _labelled,
)
from app.services.artifacts.figures import (
    LINK_RE,
    figures_warning,
    known_text,
    unsupported_figures,
)
from app.services.artifacts.pptx_slides import (
    Slide,
    _deck_end,
    _is_closing_slide,
    _is_sources_slide,
    _parse_slides,
    _sanitize_text,
    separate_slides,
    split_slides,
)
from app.prompts import format_prompt, get_prompt

logger = logging.getLogger(__name__)


def _log(msg: str, *args) -> None:
    try:
        formatted = msg % args if args else msg
    except (TypeError, ValueError):
        formatted = f"{msg} {args}"
    print(f"[pptx_gen] {formatted}", flush=True)


# ── Dirs / template registry (public surface preserved) ──────────────


def _get_reports_dir() -> Path:
    """Write deliverables beside the files served by the reports API."""
    directory = report_output_directory.get() or settings.get_data_dir() / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def get_custom_templates_dir() -> Path:
    """Persist user templates under data; preserve existing source-tree uploads."""
    directory = settings.get_data_dir() / "templates" / "pptx" / "custom"
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / ".legacy-imported"
    if not marker.exists():
        legacy = _get_templates_dir() / "custom"
        for source in legacy.glob("*.pptx"):
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(source.read_bytes())
                    stream.close()
                    try:
                        os.link(temporary, directory / source.name)
                    except FileExistsError:
                        pass
                finally:
                    temporary.unlink(missing_ok=True)
        marker.touch()
    return directory


def _get_templates_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "templates" / "pptx"


AVAILABLE_TEMPLATES = list(BUILTIN_THEMES)
DEFAULT_TEMPLATE = "corporate"

# Hard cap so a runaway LLM cannot produce an unusable 60-slide deck.
MAX_SLIDES = 25
# Combining more slides than this would change the deck too much.
MAX_COMBINED = 3
# Other pairs tried in one deck after a combined slide was not usable.
MAX_COMBINE_RETRIES = 2
# Requests for the missing slides when the writer stops too early.
MAX_CONTINUATIONS = 3
# Slides to redraw when every slide of a deck is a bullet list.
MAX_REDRAWN = 2


async def _get_available_templates_from_db() -> list[str]:
    """Query the DB for all template slugs. Falls back to hardcoded list if DB unavailable."""
    try:
        from app.db.session import async_session_factory
        from app.db.models import Template
        from sqlalchemy import select

        async with async_session_factory() as db:
            result = await db.execute(select(Template.slug))
            slugs = [r[0] for r in result.all()]
            if slugs:
                return slugs
    except Exception as e:
        _log("failed to query templates from DB, using hardcoded: %s", e)
    return AVAILABLE_TEMPLATES


async def _get_templates_with_descriptions() -> list[tuple[str, str]]:
    """Query the DB for all templates as (slug, description) tuples.

    Falls back to hardcoded list if DB unavailable. Used by the tool's
    get_dynamic_description() so the LLM can see template names and
    their descriptions.
    """
    try:
        from app.db.session import async_session_factory
        from app.db.models import Template
        from sqlalchemy import select

        async with async_session_factory() as db:
            result = await db.execute(select(Template.slug, Template.description))
            rows = result.all()
            if rows:
                return [(r[0], r[1] or "") for r in rows]
    except Exception as e:
        _log("failed to query templates with descriptions from DB: %s", e)
    return [(slug, desc) for slug, desc in _builtin_theme_catalog()]


# ── Custom-template theme extraction ──────────────────────────────────
#
# Uploaded templates are used AS A THEME: we read their theme palette
# and fonts, then render with the same bullet-proof engine.  Their XML
# never enters the generated file, so even a quirky upload cannot
# corrupt a deck.

_SYSCLR_MAP = {"windowText": "000000", "window": "FFFFFF", "none": "000000"}


def _theme_from_template(template_path: Path) -> ThemeSpec:
    """Extract a ThemeSpec from a .pptx template's theme1.xml + master."""
    from pptx import Presentation

    fallback = BUILTIN_THEMES[DEFAULT_TEMPLATE]
    try:
        prs = Presentation(str(template_path))
        master = prs.slide_masters[0]

        # ── Locate the theme part through the master's relationships ──
        theme_el = None
        for rel in master.part.rels.values():
            if rel.reltype.endswith("/theme"):
                from lxml import etree

                theme_el = etree.fromstring(rel.target_part.blob)
                break
        if theme_el is None:
            return fallback

        A = "http://schemas.openxmlformats.org/drawingml/2006/main"

        def _clr(tag: str) -> Optional[RGBColor]:
            el = theme_el.find(f".//{{{A}}}clrScheme/{{{A}}}{tag}")
            if el is None:
                return None
            srgb = el.find(f"{{{A}}}srgbClr")
            if srgb is not None and re.fullmatch(
                r"[0-9A-Fa-f]{6}", srgb.get("val", "")
            ):
                return _hex(srgb.get("val"))
            sysc = el.find(f"{{{A}}}sysClr")
            if sysc is not None:
                val = sysc.get("lastClr") or _SYSCLR_MAP.get(sysc.get("val", ""), "")
                if val and re.fullmatch(r"[0-9A-Fa-f]{6}", val):
                    return _hex(val)
            return None

        # ── Fonts ──
        major = minor = None
        fs = theme_el.find(f".//{{{A}}}fontScheme")
        if fs is not None:
            mj = fs.find(f".//{{{A}}}majorFont/{{{A}}}latin")
            mn = fs.find(f".//{{{A}}}minorFont/{{{A}}}latin")
            major = mj.get("typeface") if mj is not None else None
            minor = mn.get("typeface") if mn is not None else None
        title_font = (major or "").strip() or "Calibri"
        body_font = (minor or "").strip() or title_font

        # ── Palette ──
        dk1 = _clr("dk1") or _hex("1A1A1A")
        lt1 = _clr("lt1") or _hex("FFFFFF")
        dk2 = _clr("dk2") or dk1  # noqa
        lt2 = _clr("lt2") or lt1  # noqa
        accent = _clr("accent1") or _hex("3E7CB1")
        accent2 = _clr("accent2") or accent

        # ── Master background (explicit solid fill wins) ──
        from pptx.oxml.ns import qn

        bg: Optional[RGBColor] = None
        cSld = master._element.find(qn("p:cSld"))
        if cSld is not None:
            bgPr = cSld.find(f"{qn('p:bg')}/{qn('p:bgPr')}")
            if bgPr is not None:
                srgb = bgPr.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}")
                if srgb is not None and re.fullmatch(
                    r"[0-9A-Fa-f]{6}", srgb.get("val", "")
                ):
                    bg = _hex(srgb.get("val"))

        if bg is None:
            # No explicit master background → light deck on lt1.
            bg = lt1 if not _is_dark(lt1) else _blend(lt1, _hex("FFFFFF"), 0.6)
        dark = _is_dark(bg)

        # Contrast-aware text colours.
        if dark:
            title_c = lt1 if _luminance(lt1) > 0.5 else _hex("FFFFFF")
            body_c = _blend(title_c, bg, 0.75)
            muted_c = _blend(title_c, bg, 0.45)
        else:
            title_c = dk1 if _luminance(dk1) < 0.5 else _hex("1A1A1A")
            body_c = _blend(title_c, bg, 0.82)
            muted_c = _blend(title_c, bg, 0.5)

        # Text on accent surfaces: maximise contrast against the accent.
        on_accent = _hex("FFFFFF") if _luminance(accent) < 0.55 else _hex("111111")

        # Decorative style: detect a full-width outline rect ("frame")
        # on the title layout; otherwise bars on dark / circles on light.
        decor = "bars" if dark else "circles"
        try:
            layout0 = prs.slide_layouts[0]
            slide_w = int(prs.slide_width or 0)
            for shape in layout0.shapes:
                if shape.is_placeholder:
                    continue
                spPr = shape._element.find(qn("p:spPr"))
                if spPr is None:
                    continue
                prst = spPr.find(qn("a:prstGeom"))
                if prst is None or prst.get("prst") != "rect":
                    continue
                if spPr.find(qn("a:noFill")) is None or spPr.find(qn("a:ln")) is None:
                    continue
                ext = spPr.find(f"{qn('a:xfrm')}/{qn('a:ext')}")
                if (
                    ext is not None
                    and slide_w
                    and int(ext.get("cx", "0")) > 0.8 * slide_w
                ):
                    decor = "frame"
                    break
        except Exception:
            pass

        return ThemeSpec(
            name=template_path.stem.lower(),
            display_name=template_path.stem.replace("_", " ").title(),
            bg=bg,
            title=title_c,
            body=body_c,
            muted=muted_c,
            accent=accent,
            accent2=accent2,
            on_accent=on_accent,
            title_font=title_font,
            body_font=body_font,
            decor=decor,
            dark=dark,
        )
    except Exception as e:
        _log(
            "theme extraction failed for %s (%s) — using default", template_path.name, e
        )
        return fallback


def is_builtin_template(slug: str) -> bool:
    return (
        slug in BUILTIN_THEMES
        and not (get_custom_templates_dir() / f"{slug}.pptx").exists()
    )


def builtin_preview(slug: str) -> Optional[str]:
    """The rendered cover of a built-in theme, as base64 JPEG."""
    path = _get_templates_dir() / "previews" / f"{slug}.jpg"
    return base64.b64encode(path.read_bytes()).decode() if path.is_file() else None


def _resolve_theme(
    template_name: Optional[str],
) -> tuple[str, ThemeSpec]:
    """Resolve a template slug to (slug, ThemeSpec).

    Built-ins come from code. Anything else is looked up on disk
    (templates dir, then custom/ subdir) and used AS A THEME. Unknown
    slugs fall back to the default theme.
    """
    slug = (template_name or DEFAULT_TEMPLATE).lower().strip()
    # An uploaded template keeps its look if a built-in later gets its name.
    if is_builtin_template(slug):
        return slug, BUILTIN_THEMES[slug]

    templates_dir = _get_templates_dir()
    for candidate in (
        get_custom_templates_dir() / f"{slug}.pptx",
        templates_dir / f"{slug}.pptx",
    ):
        if candidate.exists():
            _log("using custom template as theme: %s", candidate.name)
            return slug, _theme_from_template(candidate)

    _log("template '%s' not found — falling back to '%s'", slug, DEFAULT_TEMPLATE)
    return DEFAULT_TEMPLATE, BUILTIN_THEMES[DEFAULT_TEMPLATE]


def _length_instruction(slide_count: Optional[int], cap: int, sources: bool) -> str:
    if slide_count:
        total = f"exactly {slide_count} slides, counting every slide"
        endings = ["the key takeaways"] + (["the sources"] if sources else [])
        content = slide_count - 1 - len(endings)
        if content < 1:
            return total + "."
        # Naming each slide keeps small models from adding endings on top.
        jobs = ["the cover", *["content"] * content, *endings]
        plan = "\n".join(f"- Slide {n}: {job}" for n, job in enumerate(jobs, 1))
        return (
            f"{total}:\n{plan}\nIf the outline has more topics than content slides, "
            f'combine related ones. Number every title to keep count, as in "# 2/{slide_count} '
            f'Title", and stop after {slide_count}/{slide_count}.'
        )
    return (
        f"the number of slides the user asked for, otherwise {min(8, cap)} to "
        f"{min(15, cap)}. Never more than {cap}."
    )


def _strip_slide_numbers(markdown: str, total: int) -> str:
    """Remove the "2/6" counters from titles: they only help the model count."""
    counter = rf"[(\[]?(?:Slide )?\d{{1,3}}\s?/\s?{total}[)\]]?"
    return re.sub(
        rf"^(#{{1,2}} +)(?:{counter}[ :.–—-]*(?=\S))?(.*?)(?:[ /|–—-]+{counter})?[ ]*$",
        r"\1\2",
        markdown,
        flags=re.MULTILINE,
    )


_ENDING_TITLES = (
    # Common words of the language, then its title for the takeaways slide.
    (re.compile(r"\b(?:le|la|les|des|une?|est|et|pour|dans)\b", re.I), "Points clés"),
    (re.compile(r"\b(?:el|los|las|una?|es|y|para|con)\b", re.I), "Puntos clave"),
    (re.compile(r"\b(?:der|die|das|und|ist|ein|eine|für|mit)\b", re.I), "Das Wichtigste"),
    (re.compile(r"[\u0600-\u06ff]{2,}"), "أهم النقاط"),
)
_ENGLISH_RE = re.compile(r"\b(?:the|and|of|to|is|are|for|with|in|a)\b", re.I)


def _translate_ending(parts: list[str]) -> list[str]:
    """Replace the "Key takeaways" title copied from the prompt in other languages."""
    text = " ".join(
        text
        for part in parts
        for slide in _parse_slides(part)
        for text in (slide.title, slide.notes, *slide.texts())
    )
    count, title = max(
        ((len(words.findall(text)), title) for words, title in _ENDING_TITLES),
        key=lambda found: found[0],
    )
    if count <= 2 * len(_ENGLISH_RE.findall(text)):
        return parts
    return [
        re.sub(r"^# +key takeaways[ ]*$", f"# {title}", part, flags=re.I | re.M) for part in parts
    ]


async def _generate_slide_markdown(
    topic: str,
    outline: Optional[str],
    model: Optional[str] = None,
    *,
    user_request: Optional[str] = None,
    evidence=None,
    slide_count: Optional[int] = None,
    max_slides: int = MAX_SLIDES,
    continuation: Optional[dict] = None,
) -> tuple[str, bool]:
    """Return the slide Markdown and whether the output limit cut it off.

    ``continuation``: values for the pptx_continue prompt, to write only the
    slides missing from a draft instead of a whole deck.
    """
    # ``model``: optional per-call override (the use_pptx_gen tool passes
    # its Brain ▸ Tools model override here). Otherwise presentation
    # generation follows the Report task slot (Settings ▸ AI ▸ Models).
    model = model or await model_prefs.resolve_task_model("report")

    if not model:
        raise RuntimeError("No LLM model configured for presentation generation")

    # Saved drafts are kept: turning a report into slides is a normal request.
    evidence = [
        item for item in evidence or [] if item.get("evidence_kind") != "outline_only"
    ]
    system = get_prompt("pptx_system")
    if evidence:
        system += "\n\n" + get_prompt("pptx_evidence")
    request = {
        "topic": topic,
        "outline": outline or "Not specified.",
        "user_request": user_request or "Not specified.",
    }
    if continuation:
        content = format_prompt("pptx_continue", **request, **continuation)
    else:
        length = _length_instruction(slide_count, max_slides, bool(evidence))
        content = format_prompt("pptx_request", **request, length=length)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]
    window = context_budget(model, 1024).window
    budget = context_budget(
        model,
        min(max(4096, agent_settings.effective().generation_limit), window // 2),
    )
    if evidence:
        messages = fit_evidence(
            messages,
            evidence,
            budget.input_limit,
            "retrieved source material for this presentation",
        )

    _log("generating slide markdown: topic=%r model=%s", topic[:60], model)

    data = await providers.chat_once(
        model,
        messages,
        think=False,
        options={"num_predict": budget.output, "num_ctx": budget.window},
        timeout=600.0,
    )
    content = data.get("message", {}).get("content", "").strip()

    if not content:
        raise RuntimeError("LLM returned empty presentation content")

    if content.startswith("```"):
        content = content.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    if slide_count:
        content = _strip_slide_numbers(content, slide_count)

    _log("slide markdown generated: %d chars", len(content))
    cut_off = "length" in (data.get("done_reason"), data.get("finish_reason"))
    return content, cut_off


# ── Post-processing: app.xml resync + printerSettings strip ───────────
#
# The ONLY two things we touch after python-pptx saves:
#   1. docProps/app.xml — python-pptx never updates it. We resync the
#      slide/word/paragraph counts and the TitlesOfParts vector, updating
#      EXISTING elements only (the pristine default contains them all in
#      schema order), so element order — and therefore schema validity —
#      is preserved.
#   2. printerSettings*.bin — the python-pptx default template ships
#      this Windows-only blob; it triggers repair prompts in
#      PowerPoint-for-Mac and Google Slides. We drop the part, its
#      relationship, and the <Default Extension="bin"> content type.

_NS = {
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
}

_PRINTER_SETTINGS_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/printerSettings"
)


def _count_words(slides: list[Slide]) -> int:
    return sum(
        len(text.split())
        for slide in slides
        for text in (slide.title, slide.notes, *slide.texts())
    )


def _count_paragraphs(slides: list[Slide]) -> int:
    return sum(bool(slide.title) + len(slide.texts()) for slide in slides)


def _fix_app_xml(data: bytes, slides: list[Slide], theme_name: str) -> bytes:
    """Resync docProps/app.xml counts IN PLACE (schema order preserved)."""
    from lxml import etree

    tree = etree.fromstring(data)
    ep = _NS["ep"]
    vt = _NS["vt"]

    slide_count = len(slides)
    notes_count = sum(1 for s in slides if s.notes)

    def _set_existing(tag_local: str, value: str) -> None:
        el = tree.find(f"{{{ep}}}{tag_local}")
        if el is not None:
            el.text = value

    # Update ONLY elements that already exist (the pristine default's
    # app.xml has all of them) — no SubElement appends that could break
    # the CT_ExtendedProperties element sequence.
    _set_existing("Slides", str(slide_count))
    _set_existing("Notes", str(notes_count))
    _set_existing("Words", str(_count_words(slides)))
    _set_existing("Paragraphs", str(_count_paragraphs(slides)))
    _set_existing("HiddenSlides", "0")
    _set_existing("MMClips", "0")

    # HeadingPairs: [Theme, 1, Slide Titles, N] — update the count variant.
    hp = tree.find(f"{{{ep}}}HeadingPairs")
    if hp is not None:
        vector = hp.find(f"{{{vt}}}vector")
        if vector is not None:
            variants = vector.findall(f"{{{vt}}}variant")
            if len(variants) >= 4:
                i4 = variants[3].find(f"{{{vt}}}i4")
                if i4 is not None:
                    i4.text = str(slide_count)

    # TitlesOfParts: theme display name + one entry per slide title.
    top = tree.find(f"{{{ep}}}TitlesOfParts")
    if top is not None:
        vector = top.find(f"{{{vt}}}vector")
        if vector is not None:
            for child in list(vector):
                vector.remove(child)
            titles = [theme_name] + [_sanitize_text(s.title) or "" for s in slides]
            for t in titles:
                lpstr = etree.SubElement(vector, f"{{{vt}}}lpstr")
                lpstr.text = t
            vector.set("size", str(len(titles)))
            vector.set("baseType", "lpstr")

    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=True)


def _strip_printer_settings_rels(data: bytes) -> bytes:
    from lxml import etree

    tree = etree.fromstring(data)
    rel_ns = _NS["rel"]
    for rel in list(tree.findall(f"{{{rel_ns}}}Relationship")):
        if rel.get("Type") == _PRINTER_SETTINGS_REL_TYPE:
            tree.remove(rel)
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=True)


def _strip_bin_content_type(data: bytes) -> bytes:
    from lxml import etree

    tree = etree.fromstring(data)
    ct_ns = _NS["ct"]
    for default in list(tree.findall(f"{{{ct_ns}}}Default")):
        if default.get("Extension") == "bin":
            tree.remove(default)
            break
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=True)


def _post_process_pptx(output_path: Path, slides: list[Slide], theme_name: str) -> None:
    """Rewrite the saved .pptx so it opens without a repair prompt."""
    import shutil
    import zipfile

    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")

    with zipfile.ZipFile(output_path, "r") as zin:
        with zipfile.ZipFile(
            tmp_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6
        ) as zout:
            for item in zin.infolist():
                name = item.filename

                # Drop Windows-only printerSettings parts entirely.
                if "printerSettings" in name:
                    continue

                data = zin.read(name)

                if name == "docProps/app.xml":
                    data = _fix_app_xml(data, slides, theme_name)
                elif name == "ppt/_rels/presentation.xml.rels":
                    data = _strip_printer_settings_rels(data)
                elif name == "[Content_Types].xml":
                    data = _strip_bin_content_type(data)

                zout.writestr(item, data)

    shutil.move(str(tmp_path), str(output_path))
    _log(
        "post-processed %s: app.xml resynced (%d slides), printerSettings stripped",
        output_path.name,
        len(slides),
    )


# ── Public API ────────────────────────────────────────────────────────


def _build_pptx(
    slides: list[Slide], theme: ThemeSpec, topic: str, output_path: Path
) -> None:
    """Build the .pptx: render → save → safe post-process → verify."""
    slides = _continued(slides)
    _render_deck(slides, theme, topic, output_path)

    try:
        _post_process_pptx(output_path, slides, theme.display_name)
    except Exception as e:
        _log("post-process warning (non-fatal): %s", e)

    # Defense in depth: reopen with python-pptx and sanity-check.
    try:
        from pptx import Presentation as _P

        check = _P(str(output_path))
        if len(check.slides) != len(slides):
            _log(
                "WARNING: slide count mismatch after save (%d on disk vs %d expected)",
                len(check.slides),
                len(slides),
            )
    except Exception as e:
        _log("WARNING: generated file failed reopen check: %s", e)


def _slide_passages(slides) -> list[tuple[str, str]]:
    """The text of each slide to check, without code and the sources slide."""
    return [
        (f"slide {position}", text)
        for position, slide in enumerate(slides, 1)
        if not _is_sources_slide(slide)
        for text in (slide.title, slide.notes, *slide.texts()[: -len(slide.code) or None])
    ]


def _drop_repeated_dividers(parts: list[str]) -> list[str]:
    """Remove empty dividers that only announce the title of the next slide."""
    slides = [_parse_slides(part)[0] for part in parts]
    return [
        part
        for part, slide, following in zip(parts, slides, [*slides[1:], None])
        if not (
            following
            and slide.is_section
            and not slide.has_content
            and slide.title.casefold() == following.title.casefold()
        )
    ]


def _closest_pair(parts: list[str], rejected: list[list[str]]) -> Optional[int]:
    """Position of the two neighbouring content slides with the least text.

    Pairs in *rejected* were already tried without a usable result.
    """
    slides = [_parse_slides(part)[0] for part in parts]
    end = _deck_end(slides)
    sizes = [
        None
        if index == 0
        or index >= end
        or slide.is_section
        or slide.tables
        or slide.code
        or _is_closing_slide(slide, index, end)
        else sum(map(len, slide.texts()))
        for index, slide in enumerate(slides)
    ]
    pairs = [
        (first + second, index)
        for index, (first, second) in enumerate(zip(sizes, sizes[1:]))
        if first is not None and second is not None and parts[index : index + 2] not in rejected
    ]
    return min(pairs)[1] if pairs else None


async def _combine_extra_slides(
    parts: list[str], slide_count: int, model: Optional[str]
) -> list[str]:
    """Combine content slides until the deck has the requested length.

    Small models often write one content slide too many. When a combined slide is
    not usable another pair is tried, and in the end the deck is kept as it stands.
    """
    rejected: list[list[str]] = []
    if len(parts) - slide_count > MAX_COMBINED:
        return parts
    while len(parts) > slide_count:
        index = _closest_pair(parts, rejected)
        if index is None:
            break
        pair = "\n\n---\n\n".join(part.strip() for part in parts[index : index + 2])
        try:
            model = model or await model_prefs.resolve_task_model("report")
            data = await providers.chat_once(
                model,
                [
                    {"role": "system", "content": get_prompt("pptx_combine")},
                    {"role": "user", "content": pair},
                ],
                think=False,
                options={"num_predict": 1024},
                timeout=120.0,
            )
        except Exception as exc:  # The deck is usable as it is.
            _log("could not combine slides: %s", exc)
            break
        combined = data.get("message", {}).get("content", "").strip()
        if combined.startswith("```"):
            combined = combined.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        # Not the first slide, so that the sentences of a paragraph count.
        slides = _parse_slides(f"# Cover\n---\n{combined}")[1:]
        if (
            "length" in (data.get("done_reason"), data.get("finish_reason"))
            or len(slides) != 1
            or not slides[0].title
            or slides[0].is_section
            or len(slides[0].texts()) < 2
            or unsupported_figures(_slide_passages(slides), pair)
            or any(link.rstrip(").,;>]") not in pair for link in LINK_RE.findall(combined))
        ):
            _log("the combined slide is not usable, keeping both")
            rejected.append(parts[index : index + 2])
            if len(rejected) > MAX_COMBINE_RETRIES:
                break
            continue
        parts = [*parts[:index], f"\n{combined}\n", *parts[index + 2 :]]
    return parts


def _split_deck(markdown: str) -> list[str]:
    return [
        part
        for joined in split_slides(markdown)
        for part in separate_slides(joined)
        if _parse_slides(part)
    ]


def _draft_faults(parts: list[str], slide_count: Optional[int]) -> int:
    """Number of missing or nearly empty slides, or 0 when the draft is usable.

    Small models sometimes write a whole deck of one-line slides, or stop after
    a few. A single thin slide can be deliberate, so it does not count.
    """
    # Parsed together: the sentences of a paragraph count, except on the first slide.
    slides = _parse_slides("\n---\n".join(parts))
    end = _deck_end(slides)
    content = [
        slide
        for index, slide in enumerate(slides)
        if 0 < index < end
        and not slide.is_section
        and not _is_closing_slide(slide, index, end)
    ]
    thin = sum(len(slide.texts()) < 2 and not slide.has_visuals for slide in content)
    missing = max(0, (slide_count or 0) - len(parts))
    if (thin > 1 and 3 * thin >= len(content)) or 2 * missing >= (slide_count or 1):
        return thin + missing
    return 0


async def _add_missing_slides(
    parts: list[str], slide_count: int, topic: str, outline: Optional[str], **options
) -> list[str]:
    """Ask for the slides that are missing when the writer stopped too early.

    New slides go before an existing closing or sources slide. The deck is
    returned as it stands when the writer adds nothing usable.
    """
    for _ in range(MAX_CONTINUATIONS):
        missing = slide_count - len(parts)
        if missing <= 0 or not parts:
            break
        slides = [_parse_slides(part)[0] for part in parts]
        end = _deck_end(slides)
        has_sources = end < len(slides)
        has_closing = _is_closing_slide(slides[end - 1], end - 1, end)
        end -= has_closing
        endings = [] if has_closing or has_sources else ["the key takeaways"]
        if options.get("evidence") and not has_sources and not has_closing:
            endings.append("the sources")
        endings = endings[-missing:]
        jobs = ["content"] * (missing - len(endings)) + endings
        try:
            markdown, cut_off = await _generate_slide_markdown(
                topic,
                outline,
                slide_count=slide_count,
                continuation={
                    "draft": "\n\n---\n\n".join(part.strip() for part in parts),
                    "total": slide_count,
                    "missing": missing,
                    "plan": "\n".join(
                        f"- Slide {number}: {job}" for number, job in enumerate(jobs, end + 1)
                    ),
                },
                **options,
            )
        except Exception as exc:  # The deck is usable as it is.
            _log("could not write the missing slides: %s", exc)
            break
        written = [slide for part in split_slides(markdown) for slide in separate_slides(part)]
        if cut_off:
            written.pop()
        titles = {slide.title.casefold() for slide in slides}
        added = []
        for part in written:
            # The writer may number titles as "4: Title" instead of "4/10 Title".
            part = re.sub(
                r"^(#{1,2} +)(\d{1,3})(?: ?[:.)–—-])+ +(?=\S)",
                lambda match: match[1] if end < int(match[2]) <= slide_count else match[0],
                part,
                flags=re.MULTILINE,
            )
            parsed = _parse_slides(part)
            if not parsed or not parsed[0].has_content:
                continue
            title = parsed[0].title.casefold()
            if title and title not in titles:
                titles.add(title)
                added.append(f"\n{part.strip()}\n")
        if not added:
            _log("no usable slide was added")
            break
        if len(added) > missing:
            # Keep the ending rather than stopping mid-topic.
            added = [*added[: missing - 1], added[-1]]
        parts = [*parts[:end], *added, *parts[end:]]
    return parts


_FIGURES_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _is_plain(slide: Slide) -> bool:
    """True when the slide is drawn as an ordinary bullet list."""
    return not (
        slide.is_section
        or slide.has_visuals
        or slide.figures
        or (
            len(slide.bullets) > 1
            and all(map(_labelled, slide.bullets))
            and not slide.has_sub_points
        )
    )


async def _ask_editor(prompt: str, content: str, model: Optional[str]) -> str:
    """One short editing request. An empty text means the reply is not usable."""
    model = model or await model_prefs.resolve_task_model("report")
    data = await providers.chat_once(
        model,
        [
            {"role": "system", "content": get_prompt(prompt)},
            {"role": "user", "content": content},
        ],
        think=False,
        options={"num_predict": 512},
        timeout=120.0,
    )
    if "length" in (data.get("done_reason"), data.get("finish_reason")):
        return ""
    reply = data.get("message", {}).get("content", "").strip()
    if reply.startswith("```"):
        reply = reply.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return reply


def _figures_table(reply: str, slide: Slide) -> str:
    """The table in a reply, when every value is a figure copied from the slide."""
    rows = [line.strip() for line in reply.splitlines() if line.strip().startswith("|")]
    parsed = _parse_slides("# Table\n" + "\n".join(rows))
    if len(parsed) != 1 or len(parsed[0].tables) != 1:
        return ""
    head, *body = parsed[0].tables[0]
    text = " ".join(slide.texts())
    values = [cell for row in body for cell in row[1:]]
    names = [*head[1:], *(row[0] for row in body)]
    if (
        not 3 <= len(head) <= 4
        or not 2 <= len(body) <= 6
        or any(len(row) != len(head) for row in body)
        or not all(re.search(r"\d", cell) for cell in values)
        or not all(re.search(r"\w", name) for name in names)
        or any(re.search(r"\d", name) for name in names)
        or len(set(head[1:])) != len(head) - 1
        # Each figure is copied from the slide, and not used more often than there.
        or Counter(_FIGURES_RE.findall(" ; ".join(values))) - Counter(_FIGURES_RE.findall(text))
        # The things compared must be named on the slide.
        or any(name.casefold() not in text.casefold() for name in head[1:])
    ):
        return ""
    return "\n".join(rows)


def _labelled_bullets(reply: str, slide: Slide) -> str:
    """The slide's own bullets, each with the short label from the reply."""
    labels = [
        re.sub(r"^\s*(?:\d+\s*[.):-]|[-*•])\s*", "", line).strip(" *:.\"")
        for line in reply.splitlines()
        if line.strip()
    ]
    if (
        len(labels) != len(slide.bullets)
        or len({label.casefold() for label in labels}) != len(labels)
        or any(
            not re.search(r"[^\W\d_]{2}", label)
            or len(label) > 32
            or re.search(r"[\d:|#<>]", label)
            for label in labels
        )
    ):
        return ""
    bullets = [f"{label}: {text}" for label, text in zip(labels, slide.bullets)]
    if not all(map(_labelled, bullets)):
        return ""
    return "\n".join(f"- {bullet}" for bullet in bullets)


async def _vary_plain_deck(parts: list[str], model: Optional[str]) -> list[str]:
    """Redraw two slides as cards or a table when a whole deck is bullet lists.

    The model never rewrites a statement: it only names the bullets, or arranges
    figures that the slide already has. Titles and notes are kept.
    """
    # Parsed together: a paragraph is shown as a list, except on the first slide.
    slides = _parse_slides("\n---\n".join(parts))
    if len(slides) != len(parts):
        return parts
    end = _deck_end(slides)
    content = [
        index for index in range(1, end) if not _is_closing_slide(slides[index], index, end)
    ]
    if len(content) < 3 or not all(_is_plain(slides[index]) for index in content):
        return parts
    figures = {
        index: len(set(_FIGURES_RE.findall(" ".join(slides[index].texts()))))
        for index in content
    }
    ranked = sorted(
        (
            index
            for index in content
            if 2 <= len(slides[index].bullets) <= 6
            # Cards and tables have no place for sub-points.
            and not slides[index].has_sub_points
            # Their marks and notes would no longer match.
            and not slides[index].footnotes
            # "Source: ..." would get a second label.
            and not any(re.match(r"[^:]{2,32}:\s", text) for text in slides[index].bullets)
        ),
        key=lambda index: (-min(4, figures[index]), index % 2, index),
    )
    parts, changed = list(parts), 0
    for index in ranked[: MAX_REDRAWN + 1]:
        if changed == MAX_REDRAWN:
            break
        slide = slides[index]
        try:
            body = ""
            if figures[index] >= 4:
                text = "\n".join([f"# {slide.title}", *(f"- {text}" for text in slide.bullets)])
                body = _figures_table(await _ask_editor("pptx_table", text, model), slide)
            if not body:
                text = "\n".join(f"{n}. {text}" for n, text in enumerate(slide.bullets, 1))
                body = _labelled_bullets(await _ask_editor("pptx_labels", text, model), slide)
        except Exception as exc:  # The deck is usable as it is.
            _log("could not redraw a slide: %s", exc)
            break
        lines = parts[index].strip().splitlines()
        notes = [line for line in lines if line.lstrip().startswith(">")]
        intro = [slide.lead, ""] if slide.lead else []
        redrawn = "\n" + "\n".join([lines[0], "", *intro, body, "", *notes]).strip() + "\n"
        if (
            not body
            or not lines[0].startswith("# ")
            or [one.lead for one in _parse_slides(redrawn)] != [slide.lead]
        ):
            _log("the redrawn slide is not usable, keeping the bullets")
            continue
        parts[index] = redrawn
        changed += 1
    return parts


async def generate_presentation(
    topic: str,
    outline: Optional[str] = None,
    template: Optional[str] = None,
    model: Optional[str] = None,
    max_slides: Optional[int] = None,
    slide_count: Optional[int] = None,
    user_request: Optional[str] = None,
    evidence=None,
) -> dict:
    """Generate a presentation and save it to disk.

    ``max_slides`` overrides the MAX_SLIDES cap (the use_pptx_gen tool
    passes its Brain ▸ Tools configured value); None → MAX_SLIDES.
    """
    cap = max(1, int(max_slides)) if max_slides else MAX_SLIDES
    report_id = str(uuid.uuid4())
    reports_dir = _get_reports_dir()
    slug, theme = _resolve_theme(template)

    if slide_count:
        slide_count = max(1, min(cap, int(slide_count)))
    writer_options = {
        "model": model,
        "user_request": user_request,
        "evidence": evidence,
        "max_slides": cap,
    }
    markdown_content, cut_off = await _generate_slide_markdown(
        topic, outline, slide_count=slide_count, **writer_options
    )
    warnings = []
    parts = _split_deck(markdown_content)
    if faults := _draft_faults(parts, slide_count):
        _log("%d missing or nearly empty slides, writing a second draft", faults)
        try:
            second, second_cut_off = await _generate_slide_markdown(
                topic, outline, slide_count=slide_count, **writer_options
            )
        except Exception as exc:  # The first draft can still be completed.
            _log("could not write a second draft: %s", exc)
        else:
            second_parts = _split_deck(second)
            if second_parts and _draft_faults(second_parts, slide_count) < faults:
                parts, cut_off = second_parts, second_cut_off
    if cut_off and len(parts) > 1:
        # The last slide stops mid-sentence, so it is not worth showing.
        parts.pop()
    parts = _drop_repeated_dividers(parts)
    if slide_count:
        parts = await _add_missing_slides(
            parts,
            slide_count,
            topic,
            outline,
            **writer_options,
        )
        parts = await _combine_extra_slides(parts, slide_count, model)
    if cut_off and (not slide_count or len(parts) < slide_count):
        warnings.append("The output limit was reached, so the end of the deck is missing.")
    if len(parts) > cap:
        _log("capping deck at %d slides (LLM produced %d)", cap, len(parts))
        warnings.append(f"The deck was shortened from {len(parts)} to {cap} slides.")
        # Keep the ending (takeaways or sources) rather than stopping mid-topic.
        parts = [*parts[: cap - 1], parts[-1]] if cap > 1 else parts[:1]
    parts = await _vary_plain_deck(parts, model)
    parts = _translate_ending(parts)
    # The saved source is precisely what is rendered, including any cap.
    rendered_source = "\n---\n".join(parts)
    slides = _parse_slides(rendered_source)
    if not slides:
        raise RuntimeError("No slides parsed from LLM output")
    if slide_count and len(slides) != slide_count:
        warnings.append(
            f"{slide_count} slides were requested, {len(slides)} were made. This is not a "
            "limit of the tool: the writing model did not follow the count, and trying "
            "again can help."
        )
    # Small models invent plausible numbers, and the app cannot check them.
    if not evidence and any(
        re.search(r"\d", text) for slide in slides[1:] for text in slide.texts()
    ):
        warnings.append(
            "No sources were used, so the figures need checking before presenting."
        )
    if evidence:
        missing = unsupported_figures(
            _slide_passages(slides), known_text(evidence, topic, outline, user_request)
        )
        if missing:
            warnings.append(figures_warning(missing))
    _log("parsed %d slides from markdown (theme=%s)", len(slides), slug)

    output_path = reports_dir / f"{report_id}.pptx"
    await asyncio.to_thread(_build_pptx, slides, theme, topic, output_path)

    if not output_path.exists():
        raise RuntimeError(f"PPTX file was not created: {output_path}")

    file_size = output_path.stat().st_size

    await asyncio.to_thread(
        capture_source,
        reports_dir,
        report_id,
        rendered_source,
        "presentation",
        {"topic": topic, "template": slug, "format": "pptx"},
    )
    _log(
        "presentation saved: %s (%d bytes, %d slides)",
        output_path.name,
        file_size,
        len(slides),
    )

    # ── Optional LibreOffice thumbnail (works fine without it) ──
    # The thumbnail URL is always exposed; the endpoint generates on-demand
    # if the cached file is missing (e.g. LibreOffice was installed after
    # the presentation was created, or generation failed at the time).
    thumb_path = reports_dir / f"{report_id}_thumb.jpg"
    try:
        from app.services.documents import libreoffice
        from app.services.documents import previews as document_previews

        if libreoffice.is_available():
            _log("generating thumbnail via LibreOffice...")
            cached = await document_previews.generate_and_cache_thumbnail(
                output_path, thumb_path, max_width=400
            )
            if cached:
                _log("thumbnail generated at creation time")
            else:
                _log("thumbnail generation failed — will retry on-demand")
        else:
            _log("LibreOffice not available — skipping thumbnail generation")
    except Exception as e:
        _log("thumbnail generation error (non-fatal): %s", e)

    safe_topic = re.sub(r"[^\w\s-]", "", topic)[:50].strip()
    safe_topic = re.sub(r"[\s-]+", "_", safe_topic) or "presentation"
    filename = f"{safe_topic}.pptx"

    rel_path = f"reports/{report_id}.pptx"

    return {
        "type": "presentation",
        "format": "pptx",
        "filename": filename,
        "file_path": rel_path,
        "download_url": f"/api/reports/{report_id}/download",
        "thumbnail_url": f"/api/reports/{report_id}/thumbnail",
        "report_id": report_id,
        "created_at": int(time.time()),
        "slide_count": len(slides),
        "slide_titles": [_sanitize_text(slide.title) for slide in slides],
        "template": slug,
        "warnings": warnings,
    }

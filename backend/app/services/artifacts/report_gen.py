"""
Report generation service — LLM generates Markdown, then converts to
PDF (via WeasyPrint) or DOCX (via python-docx).

Pipeline:
  1. Call the chat model with a report-generation prompt (topic + outline)
     → produces a well-structured Markdown document.
  2. Convert Markdown → target format:
     - PDF: Markdown → HTML → a fully designed document with a full-bleed
       cover page, a table of contents (with dotted leaders + page numbers),
       numbered sections, styled tables/callouts, running headers and
       "Page X of Y" footers. All content pages share identical margins —
       only the cover is full-bleed, by design.
     - DOCX: Markdown → a styled Word document with a title page, a TOC
       field (auto-updates in Word), colored headings, zebra tables,
       page-number footer and code-block styling.
  3. Save to data/reports/{report_id}.{ext}

Both paths consume the same Markdown, so the LLM generation prompt is
identical regardless of output format.

Design system (shared by both formats):
  Navy   #16304F — headings, table headers, cover background
  Steel  #1B3A5C — sub-headings
  Gold   #C9A227 — accents (cover band, rules, section numbers, markers)
  Ink    #2A2F36 — body text     Muted #5C6470 — secondary text
  Zebra  #F4F6F9 — table striping / callout tint #FAF6EA

WeasyPrint requires system libs (pango, cairo) — see the backend
Dockerfile for the apt-get install. If WeasyPrint import fails at
runtime (e.g. missing libs), PDF generation degrades gracefully: the
tool returns an error instead of crashing the backend.
"""

from __future__ import annotations

import asyncio
import html as _html
import json
import logging
import re
import time
import uuid
from datetime import date as _date
from pathlib import Path
from typing import Optional

from app.config import settings
from app.services.chat.temporary import report_output_directory
from app.services.inference import model_prefs
from app.services.inference import providers
from app.services.artifacts.file_details import set_file_details
from app.services.artifacts.sources import (
    capture_source,
    sections_for,
    markdown_heading_starts,
)
from app.core.prompt_security import untrusted_context_message
from app.services.agent_runtime.context_compactor import context_budget, estimate_request_tokens
from app.services.artifacts.figures import (
    figures_warning,
    known_text,
    unsupported_figures,
)
from app.services.artifacts.report_evidence import bounded_evidence, fit_evidence
from app.services.artifacts.report_language import (
    AFTER_BIDI,
    ENGLISH,
    RIGHT_TO_LEFT_CSS,
    ReportLanguage,
    report_language,
    set_docx_right_to_left,
)
from app.services.artifacts.report_markdown import (
    Segment,
    block_text,
    inline_segments,
    inline_text,
    is_note_mark,
    markdown_blocks,
    markdown_to_html,
)
from app.services.artifacts.report_math import script_text
from app.services.artifacts.report_notes import NOTE_LINK, without_note_marks
from app.prompts import get_prompt, format_prompt
from app.services.agent_runtime import settings as agent_settings

logger = logging.getLogger(__name__)


def _log(msg: str, *args) -> None:
    try:
        formatted = msg % args if args else msg
    except (TypeError, ValueError):
        formatted = f"{msg} {args}"
    print(f"[report_gen] {formatted}", flush=True)


# ── Data directory ───────────────────────────────────────────────────


def _get_reports_dir() -> Path:
    """Write deliverables beside the files served by the reports API."""
    directory = report_output_directory.get() or settings.get_data_dir() / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


# ── Design tokens (shared by PDF + DOCX) ─────────────────────────────

NAVY = "16304F"  # headings, table headers, cover
STEEL = "1B3A5C"  # sub-headings
GOLD = "C9A227"  # accents
INK = "2A2F36"  # body text
MUTED = "5C6470"  # secondary text
ZEBRA = "F4F6F9"  # table striping
CALLOUT_BG = "FAF6EA"  # blockquote tint
CODE_BG = "F1F3F6"  # code background


async def _generate_markdown(
    topic: str,
    outline: Optional[str],
    model: Optional[str] = None,
    evidence=None,
    requirements=None,
    user_request=None,
    draft=None,
    progress=None,
) -> str:
    """Call the LLM to generate a Markdown report.

    ``model``: optional per-call override (the use_report_gen tool passes
    its Brain ▸ Tools model override here). Falls back to the Report
    task slot (Settings ▸ AI ▸ Models) when not provided.
    """
    # Report task slot (Settings ▸ AI ▸ Models) — unless overridden
    model = model or await model_prefs.resolve_task_model("report")

    if not model:
        raise RuntimeError("No LLM model configured for report generation")

    if (
        draft
        and not outline
        and any(
            section["content"].lstrip().startswith("## ")
            for section in sections_for(draft["source"], "report")
        )
    ):
        return await _revise_chapters(
            model, topic, draft, requirements, user_request, evidence, progress
        )

    user_content = format_prompt(
        "report_request",
        topic=topic,
        outline=outline or "Not specified.",
        requirements=requirements or "Not specified.",
        user_request=user_request or "Not specified.",
    )

    messages = [
        {
            "role": "system",
            "content": get_prompt("report_system")
            + (
                "\n\n" + get_prompt("report_outline_system") if outline or draft else ""
            ),
        },
        {"role": "user", "content": user_content},
    ]

    options = {"num_predict": 4096}
    evidence = [
        item
        for item in evidence or []
        if item.get("evidence_kind") not in {"outline_only", "generated_draft"}
    ]
    if draft:
        messages[0]["content"] += "\n\n" + get_prompt("report_revision")
        messages.insert(
            1,
            untrusted_context_message(
                "complete saved report draft (not primary evidence)",
                json.dumps(
                    {**draft, "statistics": draft_statistics(draft)},
                    ensure_ascii=False,
                ),
            ),
        )
    if evidence or draft or user_request or requirements:
        messages[0]["content"] += "\n\n" + get_prompt("report_evidence")
        # Reserve space for generation even on small-context report models.
        window = context_budget(model, 1024).window
        budget = context_budget(
            model,
            min(max(4096, agent_settings.effective().generation_limit), window // 2),
        )
        if estimate_request_tokens(messages) >= budget.input_limit:
            raise RuntimeError(
                "The complete report draft/instructions exceed the model context budget. Increase the context window or revise selected chapters with update_artifact; the draft was not truncated."
            )

        if evidence:
            messages = fit_evidence(
                messages,
                evidence,
                budget.input_limit,
                "retrieved tool evidence for this report",
            )
        options = {"num_predict": budget.output, "num_ctx": budget.window}

    _log("generating markdown report: topic=%r model=%s", topic[:60], model)

    data = await providers.chat_once(
        model,
        messages,
        think=False,
        options=options,
        timeout=600.0,
    )
    content = data.get("message", {}).get("content", "").strip()

    if not content:
        raise RuntimeError("LLM returned empty report content")

    content = _unwrap(content)

    _log("markdown generated: %d chars", len(content))
    return content


def report_statistics(source):
    return {
        "word_count": len(source.split()),
        "sections": [
            {
                "id": section["id"],
                "title": section["title"],
                "word_count": len(section["content"].split()),
            }
            for section in sections_for(source, "report")
        ],
    }


def draft_statistics(draft):
    data = report_statistics(draft["source"])
    factor = draft.get("length_multiplier")
    if factor is not None:
        for measured, section in zip(
            data["sections"], sections_for(draft["source"], "report")
        ):
            if section["content"].lstrip().startswith("## "):
                measured["target_word_count"] = max(
                    1, round(measured["word_count"] * factor)
                )
    return data


async def _revise_chapters(
    model, topic, draft, requirements, user_request, evidence, progress
):
    """One focused call per existing chapter; no planner or inferred structure."""
    sections = sections_for(draft["source"], "report")
    counts = draft_statistics(draft)["sections"]
    chapters = [
        section for section in sections if section["content"].lstrip().startswith("## ")
    ]
    evidence = [
        item
        for item in evidence or []
        if item.get("evidence_kind") not in {"outline_only", "generated_draft"}
    ]
    window = context_budget(model, 1024).window
    budget = context_budget(
        model, min(max(4096, agent_settings.effective().generation_limit), window // 2)
    )
    pieces = []
    completed = 0
    for section, measured in zip(sections, counts):
        if not section["content"].lstrip().startswith("## "):
            pieces.append(section["content"].rstrip())
            continue
        heading, _, body = section["content"].lstrip().partition("\n")
        target = measured.get("target_word_count", "Follow the user's requested depth")
        messages = [
            {"role": "system", "content": get_prompt("report_chapter_system")},
            untrusted_context_message(
                "complete saved chapter (generated draft, not primary evidence)", body
            ),
            {
                "role": "user",
                "content": format_prompt(
                    "report_chapter_request",
                    topic=topic,
                    heading=heading,
                    word_count=measured["word_count"],
                    target=target,
                    structure=" | ".join(item["title"] for item in chapters),
                    index=completed + 1,
                    total=len(chapters),
                    user_request=user_request or "Revise the saved report",
                    requirements=requirements or "Not specified.",
                ),
            },
        ]
        if estimate_request_tokens(messages) >= budget.input_limit:
            raise RuntimeError(
                "A complete chapter exceeds the report context budget; increase the window or use targeted edits. The draft was not truncated."
            )
        if evidence:
            low, high = 64, 12000

            def supplied(limit):
                return [
                    *messages[:-1],
                    untrusted_context_message(
                        "retrieved source evidence", bounded_evidence(evidence, limit)
                    ),
                    messages[-1],
                ]

            if estimate_request_tokens(supplied(low)) > budget.input_limit:
                raise RuntimeError(
                    "No room for chapter evidence in the report context budget."
                )
            while low < high:
                mid = (low + high + 1) // 2
                if estimate_request_tokens(supplied(mid)) <= budget.input_limit:
                    low = mid
                else:
                    high = mid - 1
            messages = supplied(low)
        if progress:
            await progress(
                {
                    "stage": "writing_chapters",
                    "completed": completed,
                    "total": len(chapters),
                    "section": section["title"],
                }
            )
        for attempt in range(2):
            response = await providers.chat_once(
                model,
                messages,
                think=False,
                format="json",
                options={
                    "num_predict": budget.output,
                    "num_ctx": budget.window,
                    "temperature": 0.2,
                },
                timeout=600,
            )
            try:
                raw = response.get("message", {}).get("content", "").strip()
                fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, re.I)
                parsed = json.loads(fenced.group(1) if fenced else raw)
                revised = parsed["content"].strip()
                # Accept a redundant heading only when it names this exact
                # chapter; never scrape a different/full document into place.
                first_line, separator, remainder = revised.partition("\n")
                if (
                    separator
                    and re.fullmatch(r"#{1,2}\s+.*", first_line)
                    and first_line.lstrip("# ").strip() == heading.lstrip("# ").strip()
                ):
                    revised = remainder.strip()
                if not revised:
                    raise ValueError("Empty chapter")
                if markdown_heading_starts(revised):
                    raise ValueError("Unexpected document/chapter heading")
                if response.get("done_reason") == "length":
                    raise ValueError("Chapter was truncated")
                break
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                if attempt:
                    raise RuntimeError(
                        "The writer returned an incomplete or structurally invalid chapter; no revised file was published."
                    ) from exc
                repair = {
                    "role": "user",
                    "content": format_prompt("report_chapter_repair", error=str(exc)),
                }
                if estimate_request_tokens([*messages, repair]) > budget.input_limit:
                    raise RuntimeError(
                        "No room for chapter format repair; no revised file was published."
                    ) from exc
                messages.append(repair)
        pieces.append(heading + "\n\n" + revised)
        completed += 1
        if progress:
            await progress(
                {
                    "stage": "writing_chapters",
                    "completed": completed,
                    "total": len(chapters),
                    "section": section["title"],
                }
            )
    return "\n\n".join(pieces) + "\n"


# ── Markdown structure parsing ───────────────────────────────────────


def _unwrap(content: str) -> str:
    """The report without the code block that a model may put around it."""
    first, _, rest = content.partition("\n")
    if not re.fullmatch(r"```\s*(?:markdown|md|text)?\s*", first, re.IGNORECASE):
        return content
    fences = list(re.finditer(r"^```.*$", rest, re.MULTILINE))
    # Code blocks in the report come in pairs; the odd one closes the wrapper.
    if len(fences) % 2 and fences[-1][0].strip() == "```":
        rest = rest[: fences[-1].start()]
    return rest.strip()


def _strip_md_inline(text: str) -> str:
    """The text of a title, without Markdown marks or link addresses."""
    return inline_text(text, addresses=False)


def _parse_title(markdown_content: str, topic: Optional[str] = None):
    """Split the LLM markdown into (title, subtitle, body_markdown).

    - title:    the first ``# `` heading (inline markers stripped);
                falls back to the topic, then "Report".
    - subtitle: a single-line *italic* paragraph right after the title
                (what the prompt asks for); falls back to the topic when
                it differs from the title, else "".
    - body:     everything else. Only a remark before the title, such as
                "Here is your report:", is left out.
    """
    source = markdown_content.strip()
    lines = source.split("\n")
    # Comments in code also start with "# ".
    headings = {source.count("\n", 0, at) for at in markdown_heading_starts(source)}
    before = ""

    title: Optional[str] = None
    subtitle: Optional[str] = None
    start = 0

    for i, line in enumerate(lines):
        stripped = line.strip()
        if i in headings and stripped.startswith("# "):
            title = _strip_md_inline(without_note_marks(stripped[2:], source))
            before = "\n".join(lines[:i]).strip()
            if "\n\n" not in before and not before.startswith(("#", "```", "~~~", "|")):
                before = ""
            start = i + 1
            break

    if title:
        # Optional italic subtitle directly under the title.
        j = start
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines):
            candidate = lines[j].strip()
            m = re.fullmatch(r"\*(.+?)\*|_(.+?)_", candidate)
            if m:
                subtitle = without_note_marks(m.group(1) or m.group(2) or "", source).strip()
                start = j + 1

    if not title:
        title = (topic or "Report").strip() or "Report"
    if not subtitle:
        topic_clean = (topic or "").strip()
        if topic_clean and topic_clean.lower() != title.lower():
            subtitle = topic_clean

    body = "\n\n".join(part for part in (before, "\n".join(lines[start:]).strip()) if part)
    return title, subtitle or "", body


def _format_date(language: ReportLanguage = ENGLISH) -> str:
    return language.date(_date.today())


# ── Markdown → PDF (WeasyPrint) ──────────────────────────────────────

# CSS for the designed PDF output.
#
# Page architecture:
#   @page       → content pages: consistent 22/20mm margins, running
#                 header (title left, date right), "Page X of Y" footer.
#   @page cover → the full-bleed cover page (margin 0, no header/footer).
#
# NOTE: there is deliberately NO `@page :first { margin: 0 }` rule —
# that was the old bug: it stripped margins from the FIRST CONTENT page
# because no real cover page existed. Now only `.cover` (which IS the
# cover) uses the full-bleed `cover` named page.
_PDF_CSS = """
@page {
    size: A4;
    margin: 22mm 20mm 22mm 20mm;

    @top-left {
        content: "__DOC_TITLE__";
        font-family: 'Liberation Sans', Helvetica, Arial, sans-serif;
        font-size: 8pt;
        color: #8A94A3;
        vertical-align: bottom;
        padding-bottom: 4mm;
    }
    @top-right {
        content: "__DOC_DATE__";
        font-family: 'Liberation Sans', Helvetica, Arial, sans-serif;
        font-size: 8pt;
        color: #8A94A3;
        vertical-align: bottom;
        padding-bottom: 4mm;
    }
    @bottom-center {
        content: "__PAGE__ " counter(page) " __OF__ " counter(pages);
        font-family: 'Liberation Sans', Helvetica, Arial, sans-serif;
        font-size: 8.5pt;
        color: #8A94A3;
        vertical-align: top;
        padding-top: 4mm;
    }
}
@page cover {
    margin: 0;
    @top-left { content: none; }
    @top-right { content: none; }
    @bottom-center { content: none; }
}

html { font-size: 11pt; }
body {
    font-family: 'Liberation Sans', Helvetica, Arial, sans-serif;
    line-height: 1.55;
    color: #2A2F36;
    margin: 0;
    padding: 0;
}

/* ── Cover page (full-bleed, by design) ─────────────────────────── */
.cover {
    page: cover;
    position: relative;
    width: 210mm;
    height: 297mm;
    background: linear-gradient(160deg, #1B3A5C 0%, #16304F 45%, #0D1E31 100%);
    color: #FFFFFF;
    page-break-after: always;
}
.cover-band {
    position: absolute;
    top: 0; left: 0; right: 0;
    height: 7mm;
    background: #C9A227;
}
.cover-ring {
    position: absolute;
    right: -28mm; bottom: -28mm;
    width: 108mm; height: 108mm;
    border: 1.1mm solid rgba(201, 162, 39, 0.28);
    border-radius: 50%;
}
.cover-ring2 {
    right: -12mm; bottom: -42mm;
    width: 84mm; height: 84mm;
    border-color: rgba(255, 255, 255, 0.09);
}
.cover-glow {
    position: absolute;
    left: -34mm; top: -34mm;
    width: 110mm; height: 110mm;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.04);
}
.cover-body {
    position: absolute;
    top: 96mm; left: 24mm; right: 24mm;
}
.cover-eyebrow {
    font-size: 10pt;
    font-weight: 700;
    letter-spacing: 3pt;
    text-transform: uppercase;
    color: #C9A227;
    margin-bottom: 10mm;
}
.cover-title {
    font-family: 'Liberation Serif', Georgia, 'Times New Roman', serif;
    font-size: 30pt;
    font-weight: 700;
    line-height: 1.22;
    margin: 0 0 9mm 0;
}
.cover-rule {
    width: 26mm;
    height: 1.3mm;
    background: #C9A227;
    margin-bottom: 9mm;
}
.cover-subtitle {
    font-size: 13pt;
    line-height: 1.5;
    color: rgba(255, 255, 255, 0.85);
    margin: 0;
}
.cover-meta {
    position: absolute;
    bottom: 22mm; left: 24mm; right: 24mm;
    border-top: 0.35mm solid rgba(255, 255, 255, 0.25);
    padding-top: 6mm;
    font-size: 9.5pt;
    color: rgba(255, 255, 255, 0.75);
}
.cover-meta-topic { font-weight: 700; color: rgba(255, 255, 255, 0.92); }
.cover-meta-row { margin: 1mm 0; }

/* ── Table of contents ──────────────────────────────────────────── */
.toc {
    page-break-after: always;
}
.toc-title {
    font-family: 'Liberation Serif', Georgia, 'Times New Roman', serif;
    font-size: 21pt;
    font-weight: 700;
    color: #16304F;
    margin: 0 0 4mm 0;
    padding-bottom: 3mm;
    border-bottom: 0.9pt solid #C9A227;
}
.toc-list {
    list-style: none;
    margin: 8mm 0 0 0;
    padding: 0;
}
.toc-list li { margin: 3.2mm 0; }
.toc-list a {
    text-decoration: none;
    color: #26313F;
}
.toc-list li.lvl2 > a {
    font-weight: 700;
    font-size: 10.5pt;
}
.toc-list li.lvl3 > a {
    color: #5C6470;
    font-size: 9.5pt;
    padding-left: 7mm;
    font-weight: 400;
}
.toc-list a::after {
    content: leader(".") " " target-counter(attr(href), page);
    color: #8A94A3;
    font-weight: 400;
}

/* ── Content sections ───────────────────────────────────────────── */
.content { counter-reset: section; overflow-wrap: anywhere; }
.content h1 {
    font-family: 'Liberation Serif', Georgia, 'Times New Roman', serif;
    font-size: 19pt;
    font-weight: 700;
    color: #16304F;
    margin: 20pt 0 8pt 0;
    padding-bottom: 3pt;
    border-bottom: 0.7pt solid #DDE3EA;
    break-after: avoid;
}
.content h2 {
    font-size: 14.5pt;
    font-weight: 700;
    color: #16304F;
    margin: 20pt 0 8pt 0;
    padding-bottom: 3pt;
    border-bottom: 0.7pt solid #DDE3EA;
    counter-increment: section;
    break-after: avoid;
}
.content h2::before {
    content: counter(section, decimal-leading-zero);
    color: #C9A227;
    font-size: 12pt;
    font-weight: 700;
    margin-right: 7pt;
}
.content h3 {
    font-size: 11.5pt;
    font-weight: 700;
    color: #1B3A5C;
    margin: 14pt 0 5pt 0;
    break-after: avoid;
}
.content h4, .content h5, .content h6 {
    font-size: 10.5pt;
    font-weight: 700;
    color: #1B3A5C;
    margin: 11pt 0 4pt 0;
    break-after: avoid;
}
.content h3::before {
    content: "";
    display: inline-block;
    width: 5pt; height: 5pt;
    background: #C9A227;
    margin-right: 5pt;
    vertical-align: 1pt;
}
.content p {
    margin: 6pt 0;
    text-align: justify;
}

/* Executive-summary callout (wrapped by _wrap_summary) */
.summary {
    background: #F4F6F9;
    border-left: 2.5pt solid #C9A227;
    padding: 9pt 12pt 3pt 12pt;
    margin: 10pt 0 12pt 0;
    break-inside: avoid;
}
.summary > p:first-child { margin-top: 0; }
.summary > p:last-child { margin-bottom: 3pt; }

/* Lists */
ul, ol { margin: 6pt 0 8pt 0; padding-left: 18pt; }
li { margin: 2.5pt 0; }
li::marker { color: #C9A227; }

/* Footnotes, and other small raised or lowered text */
sup, sub { font-size: 70%; line-height: 0; }
sup a[href^="__NOTE_LINK__"] { color: #1B3A5C; text-decoration: none; }
.notes { font-size: 9.5pt; line-height: 1.45; color: #4A5462; }

/* Tables */
table {
    width: 100%;
    border-collapse: collapse;
    margin: 11pt 0 13pt 0;
    font-size: 9.5pt;
    line-height: 1.4;
}
thead th {
    background: #16304F;
    color: #FFFFFF;
    font-weight: 700;
    text-align: left;
    padding: 5.5pt 8pt;
    border: 0.5pt solid #16304F;
}
tbody td {
    border: 0.5pt solid #D7DDE5;
    padding: 5pt 8pt;
    vertical-align: top;
}
tbody tr:nth-child(even) { background: #F4F6F9; }
/* Words may only be cut in tables that would leave the page. */
table { overflow-wrap: normal; }
table.wide { table-layout: fixed; font-size: 8pt; overflow-wrap: anywhere; hyphens: auto; }
.wide thead th, .wide tbody td { padding: 4pt; box-sizing: border-box; }
thead { break-inside: avoid; break-after: avoid; }
tr { break-inside: avoid; }

/* Blockquote → callout */
blockquote {
    border-left: 2.5pt solid #C9A227;
    background: #FAF6EA;
    color: #4A5462;
    margin: 10pt 0;
    padding: 8pt 12pt;
}
blockquote p { margin: 3pt 0; }

/* Code */
code {
    font-family: 'Liberation Mono', 'Courier New', monospace;
    font-size: 9pt;
    background: #F1F3F6;
    padding: 0.5pt 2.5pt;
    border-radius: 2pt;
}
pre {
    background: #F4F6F9;
    border: 0.5pt solid #E3E8EE;
    padding: 9pt 11pt;
    margin: 10pt 0;
    font-size: 8.5pt;
    line-height: 1.45;
    white-space: pre-wrap;
    break-inside: avoid;
}
/* Longer than a page anyway: start right under its heading. */
pre.long { break-inside: auto; }
pre code { background: none; padding: 0; }

/* Misc */
hr {
    border: none;
    border-top: 0.75pt solid #DDE3EA;
    margin: 14pt 0;
}
a { color: #16304F; }
strong { color: #1B3A5C; }
img { max-width: 100%; }
"""


def _markdown_to_html(md: str) -> str:
    """HTML with an id on every heading, used by the table of contents."""
    return re.sub(
        r"<pre>(?=((?:[^\n<]|<(?!/pre>))*\n){40})", '<pre class="long">', markdown_to_html(md)
    )


_H2_H3_RE = re.compile(r"<(h2|h3)\b([^>]*)>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_SCRIPT_RE = re.compile(r"<(su[bp])>([^<]*)</\1>")
_NOTE_MARK_RE = re.compile(rf'<sup><a href="{NOTE_LINK}\d+">[\d, ]+</a></sup>')


def _extract_toc_entries(body_html: str) -> list[tuple[str, str, str]]:
    """Collect (level, anchor_id, text) for every h2/h3 that has an id.

    Used to build the PDF table of contents.
    """
    entries: list[tuple[str, str, str]] = []
    for m in _H2_H3_RE.finditer(body_html):
        level = m.group(1).lower()
        attrs = m.group(2) or ""
        id_match = re.search(r'id="([^"]+)"', attrs, re.IGNORECASE)
        if not id_match:
            continue
        inner = _NOTE_MARK_RE.sub("", m.group(3))
        inner = _SCRIPT_RE.sub(lambda script: script_text(script[2], script[1]), inner)
        text = _html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        if text:
            entries.append((level, id_match.group(1), text))
    return entries


_SUMMARY_H2_HINTS = ("summary", "résumé", "synthèse", "ملخص", "الملخص")


def _wrap_summary(body_html: str) -> str:
    """Wrap the Executive Summary section's content in a callout div.

    Finds the first h2 whose text looks like an executive summary, then
    wraps everything between it and the next h2 in ``<div class="summary">``
    so it renders as a highlighted callout. No-op when not found.
    """
    h2_re = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.IGNORECASE | re.DOTALL)
    matches = list(h2_re.finditer(body_html))

    target = None
    for m in matches:
        inner = re.sub(r"<[^>]+>", "", m.group(1)).strip().lower()
        if any(hint in inner for hint in _SUMMARY_H2_HINTS):
            target = m
            break
    if target is None:
        return body_html

    start = target.end()
    end = len(body_html)
    for m in matches:
        if m.start() >= start:
            end = m.start()
            break

    return (
        body_html[:start]
        + '<div class="summary">'
        + body_html[start:end]
        + "</div>"
        + body_html[end:]
    )


def _build_cover_html(
    title: str, subtitle: str, topic: str, language: ReportLanguage = ENGLISH
) -> str:
    esc = _html.escape
    topic_line = (
        f'<div class="cover-meta-row cover-meta-topic">{esc(topic)}</div>'
        if topic
        else ""
    )
    subtitle_html = f'<p class="cover-subtitle">{esc(subtitle)}</p>' if subtitle else ""
    return f"""
<div class="cover">
    <div class="cover-band"></div>
    <div class="cover-glow"></div>
    <div class="cover-ring"></div>
    <div class="cover-ring cover-ring2"></div>
    <div class="cover-body">
        <div class="cover-eyebrow">{language.report}</div>
        <h1 class="cover-title">{esc(title)}</h1>
        <div class="cover-rule"></div>
        {subtitle_html}
    </div>
    <div class="cover-meta">
        {topic_line}
        <div class="cover-meta-row">{esc(_format_date(language))}</div>
    </div>
</div>
"""


def _build_toc_html(
    entries: list[tuple[str, str, str]], language: ReportLanguage = ENGLISH
) -> str:
    """Build the Table of Contents page HTML from (level, id, text) entries."""
    if not entries:
        return ""
    items = []
    for level, anchor, text in entries:
        items.append(
            f'<li class="lvl{level[1:]}"><a href="#{_html.escape(anchor, quote=True)}">'
            f"{_html.escape(text)}</a></li>"
        )
    return (
        '<div class="toc">'
        f'<h1 class="toc-title">{language.contents}</h1>'
        '<ul class="toc-list">' + "".join(items) + "</ul></div>"
    )


def _css_escape(value: str) -> str:
    """Escape a string for safe embedding inside a CSS double-quoted string."""
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _generate_pdf(
    markdown_content: str,
    output_path: Path,
    topic: Optional[str] = None,
) -> None:
    """Convert Markdown → a designed PDF via WeasyPrint.

    Document layout: full-bleed cover page → table of contents → numbered
    content sections. Only the cover is full-bleed; every content page
    uses the same @page margins (this fixes the old bug where the first
    content page had no margins while the rest did).
    """
    try:
        from weasyprint import HTML, CSS  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "WeasyPrint is not installed or missing system dependencies "
            "(pango/cairo). Install with: pip install weasyprint && "
            "apt-get install libpango-1.0-0 libpangoft2-1.0-0"
        ) from e

    title, subtitle, body_md = _parse_title(markdown_content, topic)
    language = report_language(markdown_content)

    body_html = _markdown_to_html(body_md)
    toc_entries = _extract_toc_entries(body_html)
    body_html = _wrap_summary(body_html)

    full_html = (
        "<!DOCTYPE html>"
        f'<html lang="{language.code}"><head><meta charset="utf-8">'
        f"<title>{_html.escape(title)}</title>"
        "</head><body>"
        + _build_cover_html(title, subtitle, topic or "", language)
        + _build_toc_html(toc_entries, language)
        + f'<div class="content">{body_html}</div>'
        + "</body></html>"
    )

    header_title = _css_escape(title if len(title) <= 60 else title[:57] + "...")
    css = _PDF_CSS + (RIGHT_TO_LEFT_CSS if language.right_to_left else "")
    for name, value in (
        ("__NOTE_LINK__", NOTE_LINK),
        ("__PAGE__", language.page),
        ("__OF__", language.of),
        ("__DOC_DATE__", _css_escape(_format_date(language))),
        ("__DOC_TITLE__", header_title),
    ):
        css = css.replace(name, value)

    HTML(string=full_html).write_pdf(str(output_path), stylesheets=[CSS(string=css)])


# ── Markdown → DOCX (python-docx) ────────────────────────────────────


def _oxml(tag: str):
    from docx.oxml import OxmlElement

    return OxmlElement(tag)


def _rgb(hex_color: str):
    from docx.shared import RGBColor

    return RGBColor.from_string(hex_color)


def _setup_docx_styles(doc) -> None:
    """Restyle Normal + Heading 1-4 with the report design system."""
    from docx.shared import Pt

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = _rgb(INK)
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.18

    h1 = doc.styles["Heading 1"]
    h1.font.name = "Cambria"
    h1.font.size = Pt(20)
    h1.font.bold = True
    h1.font.color.rgb = _rgb(NAVY)
    h1.paragraph_format.space_before = Pt(22)
    h1.paragraph_format.space_after = Pt(8)

    h2 = doc.styles["Heading 2"]
    h2.font.name = "Cambria"
    h2.font.size = Pt(15)
    h2.font.bold = True
    h2.font.color.rgb = _rgb(NAVY)
    h2.paragraph_format.space_before = Pt(16)
    h2.paragraph_format.space_after = Pt(6)
    _style_paragraph_border(h2, color=GOLD, size="12", position="bottom")

    h3 = doc.styles["Heading 3"]
    h3.font.name = "Cambria"
    h3.font.size = Pt(12.5)
    h3.font.bold = True
    h3.font.color.rgb = _rgb(STEEL)
    h3.paragraph_format.space_before = Pt(12)
    h3.paragraph_format.space_after = Pt(4)

    h4 = doc.styles["Heading 4"]
    h4.font.name = "Cambria"
    h4.font.size = Pt(11.5)
    h4.font.bold = True
    h4.font.italic = False
    h4.font.color.rgb = _rgb(STEEL)
    h4.paragraph_format.space_before = Pt(10)
    h4.paragraph_format.space_after = Pt(3)


# What follows borders and shading in a paragraph's settings.
_AFTER_SHADING = (
    *(
        f"w:{name}"
        for name in (
            "tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE "
            "autoSpaceDN bidi"
        ).split()
    ),
    *AFTER_BIDI,
)


def _style_paragraph_border(
    paragraph_or_style, color: str = GOLD, size: str = "12", position: str = "bottom"
) -> None:
    """Add a border to a paragraph or style (size is in eighths of a point)."""
    from docx.oxml.ns import qn

    # The element is <w:p> for a paragraph and <w:style> for a style.
    pPr = paragraph_or_style.paragraph_format._element.get_or_add_pPr()
    pBdr = pPr.find(qn("w:pBdr"))
    if pBdr is None:
        pBdr = _oxml("w:pBdr")
        pPr.insert_element_before(pBdr, "w:shd", *_AFTER_SHADING)
    el = _oxml(f"w:{position}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), size)
    el.set(qn("w:space"), "4")
    el.set(qn("w:color"), color)
    pBdr.append(el)


def _shade_paragraph(paragraph, fill: str) -> None:
    """Apply background shading to a paragraph."""
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    shd = _oxml("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pPr.insert_element_before(shd, *_AFTER_SHADING)


def _shade_cell(cell, fill: str) -> None:
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = _oxml("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def _style_table_borders(table, color: str = "D7DDE5") -> None:
    from docx.oxml.ns import qn

    tblPr = table._tbl.tblPr
    borders = _oxml("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = _oxml(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    tblPr.insert_element_before(
        borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"
    )


def _add_docx_title_page(
    doc, title: str, subtitle: str, topic: str, language: ReportLanguage = ENGLISH
) -> None:
    """A clean typographic title page (no header/footer on page 1)."""
    from docx.shared import Pt

    # Eyebrow
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(140)
    p.paragraph_format.space_after = Pt(14)
    # Letters of an Arabic word are joined, so they are not spaced out.
    eyebrow = language.report if language.right_to_left else " ".join(language.report.upper())
    run = p.add_run(eyebrow)
    run.font.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = _rgb(GOLD)

    # Title
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(10)
    run = p.add_run(title)
    run.font.name = "Cambria"
    run.font.size = Pt(28)
    run.font.bold = True
    run.font.color.rgb = _rgb(NAVY)

    # Gold rule
    rule = doc.add_paragraph()
    rule.paragraph_format.space_after = Pt(14)
    _style_paragraph_border(rule, color=GOLD, size="18")

    # Subtitle
    if subtitle:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        run = p.add_run(subtitle)
        run.font.italic = True
        run.font.size = Pt(12.5)
        run.font.color.rgb = _rgb(MUTED)

    # Meta — topic + date, pushed toward the bottom
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(220)
    p.paragraph_format.space_after = Pt(2)
    if topic:
        run = p.add_run(topic)
        run.font.bold = True
        run.font.size = Pt(10.5)
        run.font.color.rgb = _rgb(STEEL)

    p = doc.add_paragraph()
    run = p.add_run(_format_date(language))
    run.font.size = Pt(10)
    run.font.color.rgb = _rgb(MUTED)

    doc.add_page_break()


def _add_docx_field_run(paragraph, field_type: str, dirty: bool = False) -> None:
    """Append a fldChar run (begin/separate/end) to a paragraph."""
    from docx.oxml.ns import qn

    r = paragraph.add_run()
    fld = _oxml("w:fldChar")
    fld.set(qn("w:fldCharType"), field_type)
    if dirty:
        fld.set(qn("w:dirty"), "true")
    r._r.append(fld)


def _add_docx_instr_run(paragraph, instr: str) -> None:
    """Append a field-instruction run (e.g. ' TOC \\o "1-3" ') to a paragraph."""
    from docx.oxml.ns import qn

    r = paragraph.add_run()
    instr_text = _oxml("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = instr
    r._r.append(instr_text)


def _add_docx_toc(doc, blocks: list, language: ReportLanguage = ENGLISH) -> None:
    """Insert a real Word TOC field with a human-readable cached result.

    The cached content lists every h2/h3 section title (styled), so every
    viewer — including LibreOffice — shows a meaningful table of contents
    immediately. Because the field is marked dirty, Word regenerates it
    (page numbers + hyperlinks) automatically when the document opens.
    """
    from docx.shared import Pt

    heading = doc.add_paragraph()
    run = heading.add_run(language.contents)
    run.font.name = "Cambria"
    run.font.size = Pt(18)
    run.font.bold = True
    run.font.color.rgb = _rgb(NAVY)
    heading.paragraph_format.space_after = Pt(10)
    _style_paragraph_border(heading, color=GOLD, size="12")

    entries = [
        (int(block.tag[1]), block_text(block))
        for block in blocks
        if block.type == "heading" and block.tag in ("h2", "h3")
    ]

    if not entries:
        p = doc.add_paragraph()
        _add_docx_field_run(p, "begin", dirty=True)
        _add_docx_instr_run(p, r' TOC \o "1-3" \h \z \u ')
        _add_docx_field_run(p, "separate")
        _add_docx_field_run(p, "end")
        doc.add_page_break()
        return

    for idx, (level, text) in enumerate(entries):
        p = doc.add_paragraph()
        if idx == 0:
            # Field begins here; cached result follows the separator.
            _add_docx_field_run(p, "begin", dirty=True)
            _add_docx_instr_run(p, r' TOC \o "1-3" \h \z \u ')
            _add_docx_field_run(p, "separate")

        entry_run = p.add_run(text)
        if level == 2:
            entry_run.bold = True
            entry_run.font.size = Pt(10.5)
            entry_run.font.color.rgb = _rgb(NAVY)
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(2)
        else:
            entry_run.font.size = Pt(10)
            entry_run.font.color.rgb = _rgb(MUTED)
            p.paragraph_format.left_indent = Pt(18)
            p.paragraph_format.space_after = Pt(2)

        if idx == len(entries) - 1:
            # Field ends after the last cached entry.
            _add_docx_field_run(p, "end")

    doc.add_page_break()


def _add_docx_footer(doc, language: ReportLanguage = ENGLISH) -> None:
    """Centered 'Page X of Y' footer using PAGE / NUMPAGES fields."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    section = doc.sections[0]
    section.different_first_page_header_footer = True  # cover: no footer

    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)

    def _field(paragraph, instr: str) -> None:
        from docx.oxml.ns import qn

        r1 = paragraph.add_run()
        fld1 = _oxml("w:fldChar")
        fld1.set(qn("w:fldCharType"), "begin")
        r1._r.append(fld1)

        r2 = paragraph.add_run()
        instr_text = _oxml("w:instrText")
        instr_text.set(qn("xml:space"), "preserve")
        instr_text.text = instr
        r2._r.append(instr_text)

        r3 = paragraph.add_run()
        fld3 = _oxml("w:fldChar")
        fld3.set(qn("w:fldCharType"), "end")
        r3._r.append(fld3)

    def _styled(paragraph) -> None:
        for run in paragraph.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = _rgb(MUTED)

    p.add_run(f"{language.page} ")
    _field(p, " PAGE ")
    p.add_run(f" {language.of} ")
    _field(p, " NUMPAGES ")
    _styled(p)


def _setup_docx_page(doc) -> None:
    """A4 page with consistent 2.2/2.0cm margins."""
    from docx.shared import Cm

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)


def _add_link_run(paragraph, segment: Segment):
    """A run inside a real Word link."""
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml.ns import qn
    from docx.text.run import Run

    links = paragraph._p.findall(qn("w:hyperlink"))
    address = paragraph.part.relate_to(segment.link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = links[-1] if links and links[-1] is paragraph._p[-1] else None
    if link is None or link.get(qn("r:id")) != address:
        link = _oxml("w:hyperlink")
        link.set(qn("r:id"), address)
        paragraph._p.append(link)
    run = Run(_oxml("w:r"), paragraph)
    link.append(run._r)
    run.text = segment.text
    run.underline = True
    run.font.color.rgb = _rgb("2563A8")
    return run


def _add_segments(paragraph, node, *, size=None, color: Optional[str] = None, **style) -> None:
    """Write the text of a block with its styles and links."""
    from docx.shared import Pt

    for segment in inline_segments(node):
        external = re.match(r"(?:https?|mailto):", segment.link or "", re.IGNORECASE)
        run = _add_link_run(paragraph, segment) if external else paragraph.add_run(segment.text)
        if segment.code:
            run.font.name = "Consolas"
            run.font.size = Pt(10)
            run.font.color.rgb = _rgb("8A4B08")
        if segment.bold or style.get("bold"):
            run.bold = True
            if not external and not segment.code:
                run.font.color.rgb = _rgb(STEEL)
        if segment.italic or style.get("italic"):
            run.italic = True
        if segment.strike:
            run.font.strike = True
        if segment.position == "sub":
            run.font.subscript = True
        elif segment.position == "sup":
            run.font.superscript = True
        if size:
            run.font.size = size
        if color:
            run.font.color.rgb = _rgb(color)


# How far each list level starts from the margin, in points.
_LIST_INDENT = 18


def _add_table(doc, node, level: int = 0) -> None:
    """Add a styled table: navy header row, zebra striping, hairline borders."""
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    rows = [row.children for part in node.children for row in part.children]
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    _style_table_borders(table)
    alignments = {"end": WD_ALIGN_PARAGRAPH.RIGHT, "center": WD_ALIGN_PARAGRAPH.CENTER}
    size = Pt(8) if node.attrs.get("class") == "wide" else Pt(10)
    section = doc.sections[0]
    page = section.page_width - section.left_margin - section.right_margin
    if level:  # Under the text of its list item, and no wider than the page.
        indent = Pt(_LIST_INDENT * level)
        page -= indent
        place = _oxml("w:tblInd")
        place.set(qn("w:w"), str(indent.twips))
        place.set(qn("w:type"), "dxa")
        table._tbl.tblPr.insert_element_before(
            place, "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"
        )
    for column, share in zip(table.columns, node.meta["shares"]):
        column.width = width = int(page * share)
        for cell in column.cells:
            cell.width = width
    for index, row in enumerate(table.rows):
        properties = row._tr.get_or_add_trPr()
        properties.append(_oxml("w:cantSplit"))
        if index == 0:  # Repeated at the top of every page.
            properties.append(_oxml("w:tblHeader"))

    for r_idx, row in enumerate(rows):
        for c_idx, content in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            # Fresh cells contain a single empty paragraph — write into it
            # directly so runs[0] is always the styled content run.
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = Pt(2)
            paragraph.paragraph_format.space_after = Pt(2)
            aligned = re.search(r"text-align:\s*(\w+)", str(content.attrs.get("style", "")))
            if aligned and aligned[1] in alignments:
                paragraph.alignment = alignments[aligned[1]]
            if r_idx == 0:
                _shade_cell(cell, NAVY)
                _add_segments(paragraph, content, size=size, color="FFFFFF", bold=True)
            else:
                if r_idx % 2 == 0:
                    _shade_cell(cell, ZEBRA)
                _add_segments(paragraph, content, size=size)

    # Spacer after the table
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(4)


def _add_code_block(doc, code_lines: list[str], level: int = 0) -> None:
    """Render a fenced code block as shaded monospace paragraphs."""
    from docx.shared import Pt

    if not code_lines:
        return
    for i, line in enumerate(code_lines):
        p = doc.add_paragraph()
        if level:
            p.paragraph_format.left_indent = Pt(_LIST_INDENT * level)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(4) if i == 0 else Pt(0)
        run = p.add_run(line if line.strip() else " ")
        run.font.name = "Consolas"
        run.font.size = Pt(9.5)
        run.font.color.rgb = _rgb("3A4753")
        _shade_paragraph(p, CODE_BG)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)


def _add_quote_paragraph(doc, node) -> None:
    """Render a quoted paragraph as an indented, gold-accented callout."""
    from docx.shared import Pt

    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(18)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    _style_paragraph_border(p, color=GOLD, size="16", position="left")
    _shade_paragraph(p, CALLOUT_BG)
    _add_segments(p, node, color="4A5462", italic=True)


def _new_numbering(doc, style: str, start: int) -> int:
    """A numbered list of its own, so that it does not continue the previous one."""
    from docx.oxml.ns import qn

    numbering = doc.part.numbering_part.element
    used = doc.styles[style].element.pPr.numPr.numId.val
    model = next(num for num in numbering.num_lst if num.numId == used)
    number = numbering.add_num(model.abstractNumId.val)
    override = _oxml("w:lvlOverride")
    override.set(qn("w:ilvl"), "0")
    first = _oxml("w:startOverride")
    first.set(qn("w:val"), str(start))
    override.append(first)
    number.append(override)
    return number.numId


def _add_list(doc, node, level: int = 0) -> None:
    from docx.shared import Pt

    ordered = node.type == "ordered_list"
    # Word has three levels of list styles.
    suffix = f" {min(level, 2) + 1}" if level else ""
    style = ("List Number" if ordered else "List Bullet") + suffix
    numbering = _new_numbering(doc, style, int(node.attrs.get("start", 1))) if ordered else None
    for item in node.children:
        for position, block in enumerate(item.children):
            if block.type != "paragraph":
                _add_block(doc, block, level + 1)
                continue
            p = doc.add_paragraph(style=style if position == 0 else "List Continue" + suffix)
            p.paragraph_format.space_after = Pt(3)
            if level > 2:
                p.paragraph_format.left_indent = Pt(_LIST_INDENT * (level + 1))
            if position == 0 and numbering is not None:
                properties = p._p.get_or_add_pPr().get_or_add_numPr()
                properties.get_or_add_ilvl().val = 0
                properties.get_or_add_numId().val = numbering
            _add_segments(p, block)


def _add_block(doc, node, level: int = 0) -> None:
    if node.type == "heading":
        heading = doc.add_heading(block_text(node), level=min(int(node.tag[1]), 4))
        for segment in filter(is_note_mark, inline_segments(node)):
            heading.add_run(segment.text).font.superscript = True
    elif node.type in ("bullet_list", "ordered_list"):
        _add_list(doc, node, level)
    elif node.type == "table":
        _add_table(doc, node, level)
    elif node.type in ("fence", "code_block"):
        _add_code_block(doc, node.content.rstrip("\n").split("\n"), level)
    elif node.type == "blockquote":
        for block in node.children:
            if block.type == "paragraph":
                _add_quote_paragraph(doc, block)
            else:
                _add_block(doc, block, level)
    elif node.type == "hr":
        _style_paragraph_border(doc.add_paragraph(), color="DDE3EA", size="6")
    else:
        _add_segments(doc.add_paragraph(), node)


def _generate_docx(
    markdown_content: str,
    output_path: Path,
    topic: Optional[str] = None,
) -> None:
    """Convert Markdown → a designed Word document."""
    from docx import Document

    title, subtitle, body_md = _parse_title(markdown_content, topic)
    language = report_language(markdown_content)

    doc = Document()
    _setup_docx_styles(doc)
    _setup_docx_page(doc)
    _add_docx_title_page(doc, title, subtitle, topic or "", language)
    blocks = markdown_blocks(body_md)
    _add_docx_toc(doc, blocks, language)

    for block in blocks:
        _add_block(doc, block)

    _add_docx_footer(doc, language)
    if language.right_to_left:
        set_docx_right_to_left(doc)
    set_file_details(doc.core_properties, title)
    doc.save(str(output_path))


# ── Public API ───────────────────────────────────────────────────────


_SOURCES_TITLE_RE = re.compile(
    r"sources|r[eé]f[eé]rences|bibliograph(?:y|ie)|المصادر|المراجع", re.IGNORECASE
)
_NUMBERING_RE = re.compile(r"^\s*(?:#+\s*\d[\d.]*[.):]?|\d+[.)])\s", re.MULTILINE)


def _report_passages(markdown: str) -> list[tuple[str, str]]:
    """The text of each section to check, without code, numbering and sources."""
    text = re.sub(r"^```.*?^```", "", markdown, flags=re.MULTILINE | re.DOTALL)
    return [
        (f'"{section["title"]}"', _NUMBERING_RE.sub(" ", section["content"]))
        for section in sections_for(text, "report")
        if not _SOURCES_TITLE_RE.search(section["title"])
    ]


async def generate_report(
    topic: str,
    outline: Optional[str] = None,
    format: str = "pdf",
    model: Optional[str] = None,
    evidence=None,
    requirements=None,
    user_request=None,
    draft=None,
    progress=None,
) -> dict:
    """Generate a report and save it to disk.

    Args:
        topic: What the report is about.
        outline: Optional section outline to guide structure.
        format: "pdf" or "docx" (default "pdf").
        evidence: Application-supplied source records, bounded for the writer.

    Returns:
        Dict with: report_id, filename, file_path, download_url, format
    """
    fmt = format.lower() if format else "pdf"
    if fmt not in ("pdf", "docx"):
        fmt = "pdf"

    report_id = str(uuid.uuid4())
    reports_dir = _get_reports_dir()

    # 1. Generate Markdown via LLM
    markdown_content = await _generate_markdown(
        topic,
        outline,
        model=model,
        **{
            key: value
            for key, value in (
                ("evidence", evidence),
                ("requirements", requirements),
                ("user_request", user_request),
                ("draft", draft),
                ("progress", progress),
            )
            if value
        },
    )

    # Small models invent plausible numbers, so name the ones nobody gave them.
    warnings = []
    known = known_text(
        evidence, topic, outline, requirements, user_request, (draft or {}).get("source")
    )
    missing = unsupported_figures(_report_passages(markdown_content), known)
    if missing and (evidence or draft):
        warnings.append(figures_warning(missing))
    elif missing:
        warnings.append("No sources were used, so the figures need checking.")

    # 2. Convert to target format (run in thread pool — these are sync/CPU-bound)
    ext = "pdf" if fmt == "pdf" else "docx"
    output_path = reports_dir / f"{report_id}.{ext}"

    if fmt == "pdf":
        await asyncio.to_thread(_generate_pdf, markdown_content, output_path, topic)
    else:
        await asyncio.to_thread(_generate_docx, markdown_content, output_path, topic)

    # Verify the file was created
    if not output_path.exists():
        raise RuntimeError(f"Report file was not created: {output_path}")

    file_size = output_path.stat().st_size

    await asyncio.to_thread(
        capture_source,
        reports_dir,
        report_id,
        markdown_content,
        "report",
        {
            "topic": topic,
            "format": fmt,
            **(
                {
                    "source_artifact": {
                        "artifact_id": draft["artifact_id"],
                        "version": draft["version"],
                    }
                }
                if draft
                else {}
            ),
        },
    )
    _log("report saved: %s (%d bytes)", output_path.name, file_size)

    # Build a clean filename from the topic
    safe_topic = re.sub(r"[^\w\s-]", "", topic)[:50].strip()
    safe_topic = re.sub(r"[\s-]+", "_", safe_topic) or "report"
    filename = f"{safe_topic}.{ext}"

    # Relative path for storage (relative to data/)
    rel_path = f"reports/{report_id}.{ext}"

    return {
        "type": "report",
        "format": fmt,
        "filename": filename,
        "file_path": rel_path,
        "download_url": f"/api/reports/{report_id}/download",
        "report_id": report_id,
        "created_at": int(time.time()),
        "statistics": report_statistics(markdown_content),
        "warnings": warnings,
        **({"source_statistics": draft_statistics(draft)} if draft else {}),
    }

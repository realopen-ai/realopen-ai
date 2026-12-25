"""Sentence chunker for streaming TTS + TTS text cleaning.

The agent streams text token-by-token; TTS needs sentence-sized units.
:class:`SentenceChunker` accumulates tokens and emits a chunk when one of
these fires:

1. A sentence boundary (. ! ? … ; or a blank line) is found AND the
   accumulated text is at least ``min_chars`` long;
2. The accumulated text reaches ``max_chars`` (emit what's there, breaking
   at the last space so words are never split);
3. The flush timeout — ``flush_ms`` since the first buffered character —
   fires (checked on feed/flush calls; the voice session also polls it
   while waiting for the next token). The timeout flush only fires once
   at least ``min_chars`` are buffered (config comment for
   ``VOICE_TTS_MIN_CHARS``: "minimum chars before a timeout flush may
   fire").

``flush()`` emits any remaining text regardless of length (end of turn).

:func:`clean_for_tts` strips markdown/code-block noise before synthesis —
TTS should speak prose, not syntax.
"""

from __future__ import annotations

import re
import time
from typing import List, Optional

from app.config import settings

# Sentence-boundary: a terminator followed by whitespace, or a blank line.
# The trailing whitespace is REQUIRED so decimals ("3.14") and ellipses
# mid-word never split a chunk; a boundary at the very end of the buffer
# without following whitespace is picked up by the next token or flush().
_SENTENCE_BOUNDARY = re.compile(r"[.!?…;؟؛][ \t\r\n]+|\n[ \t]*\n")


class SentenceChunker:
    """Accumulates streamed tokens, emits TTS-sized sentence chunks."""

    def __init__(
        self,
        min_chars: Optional[int] = None,
        max_chars: Optional[int] = None,
        flush_ms: Optional[int] = None,
    ):
        if min_chars is None:
            min_chars = settings.VOICE_TTS_MIN_CHARS
        if max_chars is None:
            max_chars = settings.VOICE_TTS_MAX_CHARS
        if flush_ms is None:
            flush_ms = settings.VOICE_TTS_FLUSH_MS
        if min_chars < 1:
            raise ValueError("min_chars must be >= 1")
        if max_chars < min_chars:
            raise ValueError("max_chars must be >= min_chars")
        self.min_chars = int(min_chars)
        self.max_chars = int(max_chars)
        self.flush_ms = int(flush_ms)

        self._buffer: str = ""
        self._first_char_at: Optional[float] = None  # monotonic

    # ── public API ───────────────────────────────────────────────────

    def feed(self, token: str) -> List[str]:
        """Accumulate one agent token; return any chunks it completed.

        Feeding "" is allowed — it only re-checks the flush timeout (used
        by the TTS worker while waiting for the next token).
        """
        if token:
            self._buffer += token
            if self._first_char_at is None and self._buffer.strip():
                self._first_char_at = time.monotonic()
        return self._drain()

    def flush(self) -> List[str]:
        """Emit the remaining buffered text (end of generation)."""
        out: List[str] = []
        text = self._buffer.strip()
        if text:
            out.append(text)
        self._buffer = ""
        self._first_char_at = None
        return out

    def reset(self) -> None:
        """Drop everything (new generation / barge-in)."""
        self._buffer = ""
        self._first_char_at = None

    @property
    def buffered(self) -> str:
        """Currently buffered (unemitted) text — introspection/tests."""
        return self._buffer

    # ── internals ────────────────────────────────────────────────────

    def _drain(self) -> List[str]:
        out: List[str] = []
        out.extend(self._drain_sentence_boundaries())
        out.extend(self._drain_max_chars())
        out.extend(self._drain_timeout())
        # Empty buffer → reset the flush timer so the NEXT sentence's
        # timeout starts when its first char arrives.
        if not self._buffer.strip():
            self._buffer = ""
            self._first_char_at = None
        return [c for c in out if c.strip()]

    def _drain_sentence_boundaries(self) -> List[str]:
        """Rule 1: boundary + ≥min_chars. Skips short prefixes so a later
        boundary in the same buffer can still qualify."""
        out: List[str] = []
        while True:
            for match in _SENTENCE_BOUNDARY.finditer(self._buffer):
                pos = match.end()
                if len(self._buffer[:pos].strip()) >= self.min_chars:
                    chunk = self._buffer[:pos].strip()
                    self._buffer = self._buffer[pos:]
                    out.append(chunk)
                    break
            else:
                return out

    def _drain_max_chars(self) -> List[str]:
        """Rule 2: hard cap — break at the last space inside max_chars."""
        out: List[str] = []
        while len(self._buffer) >= self.max_chars:
            cut = self._buffer.rfind(" ", 0, self.max_chars)
            if cut <= 0:
                cut = self.max_chars
            chunk = self._buffer[:cut].strip()
            self._buffer = self._buffer[cut:]
            if chunk:
                out.append(chunk)
        return out

    def _drain_timeout(self) -> List[str]:
        """Rule 3: flush_ms since the first buffered char (≥min_chars)."""
        if self._first_char_at is None:
            return []
        elapsed_ms = (time.monotonic() - self._first_char_at) * 1000.0
        if elapsed_ms < self.flush_ms:
            return []
        if len(self._buffer.strip()) < self.min_chars:
            return []
        chunk = self._buffer.strip()
        self._buffer = ""
        self._first_char_at = None
        return [chunk] if chunk else []


def split_for_reading(text: str, min_chars: int = 300, max_chars: int = 1200) -> List[str]:
    """Split a finished answer into clean parts that can be spoken one by one."""
    # An answer that is nothing but code is still read when the user asks for it.
    spoken = clean_for_tts(text) or (text or "").strip()
    chunker = SentenceChunker(min_chars, max_chars, flush_ms=86_400_000)
    parts: List[str] = []
    for word in spoken.split():
        parts.extend(chunker.feed(word + " "))
    return parts + chunker.flush()


# ── Markdown / code noise stripping ──────────────────────────────────

# The patterns for whole lines expect single spaces and no indentation.
# No pattern may scan the same text from several starting points: whole answers
# are cleaned at once, and that would take minutes on some of them.

# Fenced code blocks (``` or ~~~), possibly with a language tag.
_RE_FENCE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_LINK = r"\[([^\[\]]*)\]\([^()]*(?:\([^()]*\)[^()]*)*\)"
# Images before links (so ![alt](url) isn't half-processed).
_RE_IMAGE = re.compile("!" + _LINK)
# Links: [text](url) → text
_RE_LINK = re.compile(_LINK)
# Inline code: `code` (and double-backtick variant)
_RE_INLINE_CODE = re.compile(r"``([^`]+)``|`([^`]+)`")
# The line between the header and the rows of a table.
_RE_TABLE_RULE = re.compile(r"^\|? ?:?-{2,}:? ?(?:\|[ :-]*)+$", re.MULTILINE)
_RE_TABLE_ROW = re.compile(r"^\|(.+)\|$", re.MULTILINE)
# A title, list item or table row is spoken as a sentence of its own.
_RE_OPEN_LINE = re.compile(
    r"^((?:#{1,6} |[-*+•] |\d+[.)] |\|).*)(?<![.!?…;:,؟؛،])$(?=\n)", re.MULTILINE
)
# ATX headers: ## Title → Title
_RE_HEADER = re.compile(r"^#{1,6} ", re.MULTILINE)
# Emphasis / strong / strikethrough markers
# A mark touches the text it styles: "5 * 3 * 2" and "snake_case_name" have none.
_RE_STRONG = re.compile(
    r"\*\*(?=\S)(\*?[^*\n]+(?:\*[^*\n]+)*)(?<=\S)\*\*"
    r"|(?<!\w)__(?=\S)(_?[^_\n]+(?:_[^_\n]+)*)(?<=\S)__(?!\w)"
)
_RE_EMPH = re.compile(r"\*(?=\S)([^*\n]+)(?<=\S)\*|(?<!\w)_(?=\S)([^_\n]+)(?<=\S)_(?!\w)")
_RE_STRIKE = re.compile(r"~~([^~\n]*)~~")
# Bullet markers (- * + •) and ordered list markers (1. / 1))
_RE_BULLET = re.compile(r"^(?:[-*+•]|\d+[.)]) ", re.MULTILINE)
# Blockquotes
_RE_QUOTE = re.compile(r"^(?:> ?)+", re.MULTILINE)
# Horizontal rules (--- *** ___)
_RE_HRULE = re.compile(r"^(?:[-*_] ?){3,}$", re.MULTILINE)
# Footnote-style markers [^1]
_RE_FOOTNOTE = re.compile(r"\[\^[^\[\]]*\]")


def _spoken_row(match: re.Match) -> str:
    cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", match[1])]
    return "- " + ", ".join(cell.replace("\\|", "|") for cell in cells if cell)


def clean_for_tts(text: str) -> str:
    """Strip markdown/code-block noise so TTS speaks prose, not syntax.

    Fenced code blocks are removed entirely (their prose description, if
    any, lives in the surrounding text); inline code, links, emphasis,
    headers and list markers are reduced to their spoken-word content.
    """
    if not text:
        return ""
    out = text
    out = _RE_FENCE.sub(" ", out)
    out = _RE_IMAGE.sub(" ", out)
    out = _RE_LINK.sub(r"\1", out)
    out = _RE_INLINE_CODE.sub(r"\1\2", out)
    out = _RE_FOOTNOTE.sub(" ", out)
    out = "\n".join(" ".join(line.split()) for line in out.split("\n"))
    out = _RE_QUOTE.sub("", out)
    out = _RE_HRULE.sub(" ", out)
    out = _RE_TABLE_RULE.sub("", out)
    out = _RE_TABLE_ROW.sub(_spoken_row, out)
    out = _RE_OPEN_LINE.sub(r"\1.", out)
    out = _RE_HEADER.sub("", out)
    out = _RE_STRONG.sub(r"\1\2", out)
    out = _RE_EMPH.sub(r"\1\2", out)
    out = _RE_STRIKE.sub(r"\1", out)
    out = _RE_BULLET.sub("", out)
    return " ".join(out.split())

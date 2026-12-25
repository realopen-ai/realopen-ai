"""Plain-text caption imports and safe, bounded video export snapshots."""

from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.config import settings
from app.services.dependencies.pip_persistence import runtime_tag
from app.services.media import ffmpeg as media_ffmpeg, subtitles

MAX_IMPORT = 1024**2
FONTS = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}


class Cue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=64)
    start: float = Field(ge=0, le=1800, strict=True)
    end: float = Field(gt=0, le=1800, strict=True)
    text: str = Field(min_length=1, max_length=subtitles.MAX_TEXT)


class Style(BaseModel):
    model_config = ConfigDict(extra="forbid")
    font: Literal["sans", "serif", "mono"] = "sans"
    size: int = Field(default=32, ge=12, le=72, strict=True)
    color: str = Field(default="#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")
    position: Literal["top", "middle", "bottom"] = "bottom"


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["soft", "burn"]
    cues: list[Cue] = Field(min_length=1, max_length=subtitles.MAX_CUES)
    style: Style = Field(default_factory=Style)

    @model_validator(mode="after")
    def valid(self):
        subtitles.validate_cues([cue.model_dump() for cue in self.cues], 1800)
        return self


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, value):
        self.parts.append(value)

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")


def import_cues(data):
    if not data or len(data) > MAX_IMPORT:
        raise ValueError("Choose subtitles under 1 MiB")
    try:
        text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeError:
        raise ValueError("Use UTF-8 or UTF-16 subtitles") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    vtt = bool(re.match(r"^WEBVTT(?:[ \t].*)?(?:\n|$)", text))
    if vtt:
        text = text.partition("\n")[2].lstrip()
    stamp = r"(?:(\d{1,3}):)?([0-5]\d):([0-5]\d)[.,](\d{3})"
    timing = re.compile(r"^" + stamp + r"\s+-->\s+" + stamp + r"(?:\s+[\w-]+:\S+)*$")
    cues = []
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip().splitlines()
        if not lines or (vtt and re.match(r"^(?:NOTE(?:\s|$)|STYLE$|REGION$)", lines[0])):
            continue
        index = 0 if "-->" in lines[0] else 1
        if index >= len(lines) or not (match := timing.fullmatch(lines[index].strip())):
            raise ValueError("Invalid SRT or WebVTT cue")
        values = match.groups()

        def seconds(values):
            hours, minutes, seconds, millis = values
            return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000

        parser = PlainText()
        parser.feed("\n".join(lines[index + 1 :]))
        parser.close()
        # Our own SRT files hide a space in "<b>" that is text, not a style.
        content = "".join(parser.parts).replace("<\u200b", "<")
        content = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", content)
        cues.append(
            {
                "id": str(uuid4()),
                "start": seconds(values[:4]),
                "end": seconds(values[4:]),
                "text": content,
            }
        )
        if len(cues) > subtitles.MAX_CUES:
            raise ValueError("Too many subtitle cues")
    if not cues:
        raise ValueError("Subtitles contain no cues")
    return subtitles.validate_cues(cues, 1800)


def transform(options, duration, start=0, end=None, speed=1):
    source = subtitles.validate_cues([cue.model_dump() for cue in options.cues], duration)
    stop = min(end if end is not None else duration, duration)
    result = []
    for cue in source:
        begin, finish = max(start, cue["start"]), min(stop, cue["end"])
        if finish - begin >= 0.001 * speed:
            result.append(
                {
                    **cue,
                    "start": round((begin - start) / speed, 3),
                    "end": round((finish - start) / speed, 3),
                }
            )
    if not result:
        raise ValueError("No subtitle cues overlap the selected video range")
    return subtitles.validate_cues(result, (stop - start) / speed)


def literal(value):
    # ASS control syntax cannot become override tags, drawing commands, or extra events.
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value).translate(
        str.maketrans({"\\": "＼", "{": "｛", "}": "｝"})
    )


def ass_time(value):
    centiseconds = round(value * 100)
    hours, rest = divmod(centiseconds, 360000)
    minutes, rest = divmod(rest, 6000)
    seconds, fraction = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{fraction:02d}"


def write_ass(path, cues, style, aspect):
    width = max(2, round(720 * aspect))
    color = style.color[1:]
    color = "&H00" + color[4:6] + color[2:4] + color[:2]
    alignment = {"top": 8, "middle": 5, "bottom": 2}[style.position]
    margin = round(width * 0.05)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: 720
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{FONTS[style.font]},{style.size},{color},{color},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,{alignment},{margin},{margin},36,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for cue in cues:
        text = literal(cue["text"]).replace("\n", r"\N")
        # ASS timestamps have centisecond precision; retain very short cues.
        finish = max(cue["end"], round(cue["start"] * 100) / 100 + 0.01)
        lines.append(
            f"Dialogue: 0,{ass_time(cue['start'])},{ass_time(finish)},Default,,0,0,0,,{text}\n"
        )
    path.write_text(header + "".join(lines), encoding="utf-8")


@lru_cache(maxsize=16)
def supported(executable, modified):
    try:
        encoders, muxers = media_ffmpeg._inventory(executable, modified)
        result = subprocess.run(
            [executable, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        filters = {
            parts[1]
            for line in result.stdout.splitlines()
            if len(parts := line.split()) > 2 and re.fullmatch(r"[.A-Z]{3}", parts[0])
        }
        editing = "libx264" in encoders and "mp4" in muxers
        return {"soft": editing and "mov_text" in encoders, "burn": editing and "ass" in filters}
    except (OSError, subprocess.SubprocessError):
        return {"soft": False, "burn": False}


def executable(mode):
    candidates = [shutil.which("ffmpeg")]
    base = settings.get_data_dir() / "video-generation" / runtime_tag() / "runtime"
    for pattern in (
        "lib/python*/site-packages/imageio_ffmpeg/binaries/ffmpeg*",
        "Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*",
    ):
        candidates.extend(str(path) for path in sorted(base.glob(pattern)) if path.is_file())
    for candidate in candidates:
        try:
            if candidate and supported(candidate, Path(candidate).stat().st_mtime_ns).get(mode):
                return candidate
        except OSError:
            continue
    return None


def capabilities():
    return {mode: executable(mode) is not None for mode in ("soft", "burn")}


def write_srt(path, cues, duration):
    safe = [{**cue, "text": literal(cue["text"])} for cue in cues]
    path.write_text(subtitles.export(safe, duration, "srt"), encoding="utf-8")

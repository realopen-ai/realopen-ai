# Video subtitles and burned captions

Open **Studio → Video → Edit** and choose a saved video or upload one. In
**Subtitles**, choose a selectable subtitle track or burn captions into the video.
Choose a completed subtitle job from Transcribe, or import an SRT/WebVTT file.
Save changes in the subtitle editor before choosing that job for export.

Imports accept UTF-8 and BOM-marked UTF-16, up to 1 MiB, 3,000 ordered cues, and
thirty minutes. Imported HTML formatting, WebVTT styles, regions, and positioning
are discarded; cues become plain text. Invalid, overlapping, empty, and
out-of-range cues are rejected. Imported cue times must fit the source video.

Exports clip cues to the selected trim range, shift the start to zero, and scale
times with export speed. A cue crossing a trim boundary is clipped rather than
dropped. An export with no overlapping cues is rejected. Queued jobs contain the
chosen cue snapshot; changing or deleting the original subtitle job does not
change a queued export. Each completed export creates a new video in the library
and preserves the original video and audio behavior selected in Edit.

## Selectable tracks

MP4 exports use a `mov_text` subtitle track, with the subtitle stream selected by
default. A compatible external player can enable or disable it. Fonts, colors,
and positioning depend on that player; browser support for embedded MP4 subtitle
tracks varies. Studio previews captions from the saved cue snapshot. Reopening a
Studio video with a saved selectable track restores its cues when editing it.
Choose **No subtitle track** to remove that track from the next export.

## Burned captions

Burned captions are permanent video pixels. Font family, relative size, text
color, and top/center/bottom placement are configurable, with an outline for
contrast. Font sizes use a 720-pixel reference height and scale with the output.
Actual glyphs depend on the fonts installed on the encoding host; a substitute
may be chosen when Arial, Times New Roman, or Courier New is unavailable.

The player overlay previews the active source cue and requested appearance,
including browser fullscreen. It is approximate: font metrics and line wrapping
can differ, native mobile fullscreen may use the platform player, and export
applies crop, trim, and speed transformations. Burned captions already present
in a saved video are not added again automatically when that video is reopened.

ASS files are generated internally from validated styles and plain cue text.
Imported ASS scripts, filter expressions, external font paths, and formatting
commands are not accepted. Backslashes and braces in cue text are rendered with
full-width literal equivalents so they cannot become ASS drawing or override
commands. Temporary subtitle files are removed after encoding or cancellation.

## FFmpeg availability

Selectable tracks require the `mov_text` encoder. Burning requires the libass
`ass` filter. Studio checks actual FFmpeg capabilities and disables unavailable
modes. It prefers the system FFmpeg and can reuse the compatible imageio FFmpeg
binary already installed inside the managed video runtime. No video model or
additional AI model is required. If no compatible binary is present, install an
FFmpeg build with the needed subtitle encoder/filter and refresh Studio.

The existing export queue provides progress, cancellation, retry, and cleanup.
Only explicitly selected video/audio/subtitle streams are mapped. Subtitle
language is tagged as undetermined rather than guessed from the text.

See the [FFmpeg subtitle filter documentation](https://ffmpeg.org/ffmpeg-filters.html#ass-1)
for libass requirements.

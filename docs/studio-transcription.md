# Studio transcription and subtitles

Open **Studio → Audio → Transcribe**. Enable Voice and install its configured ASR
model through Settings; FFmpeg is required for extraction. Transcription checks
ASR readiness independently of text-to-speech readiness and reuses the existing
local or native-host Qwen3-ASR provider. Refresh readiness after changing models.

Upload audio/video up to 100 MiB and thirty minutes, or choose a saved Studio
speech clip or video with sound. Sources are copied privately so deleting the
original does not interrupt recognition. Silent videos are rejected. FFmpeg
extracts mono 16 kHz signed 16-bit PCM while preserving delayed audio offsets.
Recognition processes bounded speech regions sequentially for subtitles and
thirty-second windows for plain transcription. Chunk boundaries can affect ASR
quality. The configured voice ASR model is retained. Word-aligned jobs use the selected
spoken language for both recognition and alignment; other jobs use the configured
ASR language.

## Subtitle timing

With **Generate subtitles** enabled, choose **Qwen3 word alignment** or
**Estimated timing**. Word alignment requires a compatible Apple Silicon native
host with at least 16 GB memory. Use **Install alignment model** in this panel
once, then select the language actually spoken in the clip. The aligner supports
Chinese, Cantonese, English, French, German, Italian, Japanese, Korean, Portuguese,
Russian, and Spanish. Arabic is unsupported; use estimated timing for it. An empty
recognition language means automatic ASR detection, so it does not implicitly
select an alignment language.

Installation creates a separate runtime with pinned MLX dependencies and the
revision-pinned Qwen3-ForcedAligner-0.6B 8-bit checkpoint. Existing benchmark
weights are verified against repository metadata and reused by hard link or copy;
the experiment environment is not modified or required afterward. Missing files
are downloaded only during installation. Weights and packages live under
`data/subtitle-alignment/<runtime-tag>/`. Containers call the native host bridge;
restart the host after updating to expose the subtitle alignment endpoints.

Alignment runs offline after recognition, in batches containing at most thirty
seconds of audio. Each worker shares the hardware lock with native ASR, TTS,
images, and video; it loads the aligner only for that batch and releases its
memory on exit. Existing shared ASR model caches are retained. Workers stop when
available system memory drops below 1 GiB, process RSS exceeds 8 GiB, swap-out grows
by more than 1 GiB, or the time budget is exceeded. RSS does not measure all Metal
allocations. Native diagnostics stay in `data/logs/subtitle-alignment.log`.

Validated word spans determine cue boundaries, with grouping around pauses,
sentence endings, readable line lengths, and duration. The ASR transcript's
punctuation and original text are retained. Recognition mistakes remain possible:
alignment does not correct the transcript. Invalid or unavailable alignment falls
back to estimated cues for those segments. The editor labels fully aligned,
mixed, estimated, and manually edited timing; a warning appears whenever fallback
was used. Existing saved subtitles keep their original timing until edited or a
new job is generated. Other hardware can continue using estimated timing without
installing another model.

## Jobs, editing, and exports

Jobs continue after closing Studio. The shared Queue badge includes active and
failed transcription jobs with Open and Cancel actions. History shows up to fifty
recent jobs; completed transcripts remain under `data/studio-transcripts/`.
Interrupted jobs are marked failed on restart. Cancellation waits for active ASR
recognition to finish; an alignment worker is killed before its hardware lock is
released. Failed and cancelled jobs remove private source snapshots and decoded
audio. Completed subtitle jobs retain a video source preview or a normalized WAV
preview; plain transcripts retain neither source media nor decoded PCM.

Select a completed subtitle job to edit cue text and start/end times. Playback
previews the active cue; editing either endpoint seeks to that position. Save
changes before exporting SRT or VTT. TXT exports saved text; JSON includes source
metadata, cues, timing method, and alignment/fallback counts when applicable.
Manual cue edits are authoritative and are labeled as manually edited timing.
Deleting a transcript removes its record and preview without deleting original
Studio media. Keep a downloaded copy for an external archive.

The isolated benchmark documents measured synthetic-speech performance in
`experiments/forced-alignment/RESULTS.md`. Real recordings, ASR mistakes, noise,
and other languages still require listening checks; no universal timing-accuracy
or processing-speed guarantee is made.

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
**Estimated timing**. Word alignment requires a supported native host with at
least 16 GB memory. Use **Install alignment model** in this panel once, then
select the language actually spoken in the clip. The aligner supports
Chinese, Cantonese, English, French, German, Italian, Japanese, Korean, Portuguese,
Russian, and Spanish. Arabic is unsupported; use estimated timing for it. An empty
recognition language means automatic ASR detection, so it does not implicitly
select an alignment language.

The runtime is selected from the native host and configured hardware profile:

| Host / profile | Runtime | Checkpoint and precision |
| --- | --- | --- |
| Apple Silicon macOS | MLX | MLX-community Qwen3-ForcedAligner-0.6B, 8-bit |
| Linux or Windows x64, NVIDIA profile | PyTorch CUDA | Official Qwen3-ForcedAligner-0.6B, BF16 when supported, otherwise FP16 |
| Linux x64/ARM64 or Windows x64, CPU profile | PyTorch CPU | Official Qwen3-ForcedAligner-0.6B, FP32 |

NVIDIA profiles require a working NVIDIA driver compatible with the pinned
PyTorch CUDA 13.2 wheels. A missing CUDA device fails setup rather than silently
switching a GPU profile to CPU. CPU profiles use the explicit CPU wheel index,
avoiding a CUDA installation. Intel macOS and Windows ARM64 are not supported by
these pinned runtimes; estimated timing remains available.

Installation creates an isolated virtual environment with pinned dependencies
and a revision-pinned checkpoint. MLX keeps its existing runtime location;
PyTorch CPU and CUDA runtimes use separate subdirectories so switching profiles
does not reuse an incompatible environment. Windows uses the native
`Scripts/python.exe` virtualenv layout and cancels the worker process tree with
`taskkill /T /F`; POSIX hosts use process groups.

Existing MLX benchmark weights are verified and reused by hard link or copy.
CPU and CUDA can reuse each other's verified official checkpoint files. MLX
quantized weights cannot be loaded by PyTorch, so switching from MLX to PyTorch
requires the official checkpoint. Missing files are downloaded only during
installation. The official `qwen-asr` package is installed without its demo/web
applications; only the aligner inference dependencies are added. Setup checks the
PyTorch import and CUDA availability before marking that runtime ready.

Weights and packages live under `data/subtitle-alignment/<runtime-tag>/`.
Containers call the native host bridge; restart the host after updating to expose
the alignment endpoints and current runtime metadata. Studio displays the active
runtime and precision instead of labeling every backend as 8-bit.

Alignment runs offline after recognition, in batches containing at most thirty
seconds of audio. Each worker shares the hardware lock with native ASR, TTS,
images, and video; it loads the aligner only for that batch and releases its
memory on exit. Existing shared ASR model caches are retained. The recognition
and alignment languages agree, and saved alignment metadata records the actual
checkpoint and backend. Workers stop when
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
new job is generated. Estimated timing remains available without installing an alignment model.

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
`experiments/forced-alignment/RESULTS.md` for MLX on Apple Silicon. The PyTorch
CPU adapter has a real forward-pass/protocol smoke check using a tiny random
test checkpoint; this checks execution, not alignment quality. Native Windows
and NVIDIA execution have not been benchmarked locally. Their selection,
installation commands, precision, model manifests, and cancellation paths have
adapter tests, and Windows inference dependencies have a binary-wheel resolution
check. CPU alignment may be slower and can hit the same bounded time/memory
budget. Real recordings, ASR mistakes, noise, and other languages still require
listening checks; no universal timing-accuracy or processing-speed guarantee is
made.

The PyTorch adapter uses the [official Qwen3ForcedAligner API](https://github.com/QwenLM/Qwen3-ASR#forcedaligner-usage).

Saved subtitle cues can also be selected in **Studio → Video → Edit** to export
a selectable track or burned captions. See [Video captions](video-captions.md).

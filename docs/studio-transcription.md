# Studio transcription

Open **Studio → Audio → Transcribe**. Enable Voice and install its configured ASR
model through the existing Settings controls; FFmpeg is required for extraction.
Transcription checks ASR readiness independently of text-to-speech readiness and
reuses the existing local or native-host Qwen3-ASR provider. No separate model
download is introduced. Refresh readiness after changing model settings.

Upload an audio/video file up to 100 MiB and thirty minutes, or choose a saved
Studio speech clip or a video with sound. Sources are copied into a private job
directory, so transcription never edits the original and survives source deletion.
Silent videos are rejected. Media is decoded locally with FFmpeg into mono 16 kHz
signed 16-bit PCM. Recognition runs in sequential thirty-second chunks with bounded
input memory; chunk boundaries can affect recognition quality. It uses the
configured ASR language/model rather than a new model selection.

Jobs continue after closing Studio. The shared Studio Queue badge includes active
and failed transcription jobs, with Open and Cancel actions. The history shows up to fifty recent jobs;
completed text remains on disk under `data/studio-transcripts/`. Interrupted jobs
are marked failed on restart and can be submitted again. Cancellation waits for
the active recognition call to finish before releasing its hardware lock and
removing temporary files. Failed, cancelled and completed jobs clean up their
source snapshots and decoded PCM. The existing ASR provider retains its shared
model cache; cancelling a job clears that job's audio state rather than unloading
models used by voice sessions. Native ASR calls now coordinate with the same
hardware lock as image/video generation and TTS. Restart the native host after
updating its ASR endpoint.

Select a completed transcript to edit it, then **Save changes** before exporting.
TXT exports plain text; JSON includes the saved text, source name, duration, model,
creation time and whether it was edited. No word timestamps, forced alignment,
SRT or VTT are claimed in this version. Internal chunk offsets describe decode
windows only; they are not included in exports. Subtitles remain a follow-up.
Deleting a transcript removes its saved text and job record without deleting the
source media. Keep a downloaded copy if you need an external archive.

Validation uses real FFmpeg extraction and substituted ASR responses. Speech
recognition quality and processing speed require testing with the installed model;
no runtime-memory or real-time performance guarantee is made for a hardware profile.

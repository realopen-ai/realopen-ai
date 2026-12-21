# Qwen3 forced-alignment benchmark

Isolated Apple Silicon experiment targeting 16 GB unified memory. This measures
an aligner given a correct transcript; it does not benchmark transcription or
change Studio dependencies. Runtime packages, pinned weights, input audio, logs,
and results stay in ignored `data/experiments/qwen3-forced-aligner/`.

Measured baseline results are recorded in [RESULTS.md](RESULTS.md).

## Prepare and run

```sh
python3 experiments/forced-alignment/benchmark_qwen3.py --prepare
python3 experiments/forced-alignment/benchmark_qwen3.py --run
```

Preparation creates a dedicated virtual environment, installs the pinned root
requirements, records the complete installed package lock, and downloads a
revision-pinned MLX 8-bit checkpoint. Completed downloads are reused. Model
inference runs offline. The optional `--bits 4` variant has its own pinned
snapshot and must be prepared separately.

Default fixtures are synthetic English speech generated locally with macOS
`say`, normalized with FFmpeg to 16 kHz mono PCM. The short, medium, longer, and
explicit-pause cases are processed serially. No additional speech model is
installed for fixture generation. Use `--voice` to choose another installed
English system voice.

To align your own correctly transcribed clip:

```sh
python3 experiments/forced-alignment/benchmark_qwen3.py --run \
  --audio /path/to/speech.wav --text-file /path/to/transcript.txt \
  --language English
```

Inputs may be up to five minutes long. Supported alignment languages are
Chinese, Cantonese, English, French, German, Italian, Japanese, Korean,
Portuguese, Russian, and Spanish. Arabic is not supported by this checkpoint.
Built-in fixtures are English; other languages need matching audio and text.

## Measurements

Each case loads the model in a fresh worker and aligns the same input four
times: the first call plus three warmed-up repeats. Reports include runtime
imports, weight loading, individual alignment durations, warmed-up median,
real-time factor, process-tree sampled RSS, process lifetime peak RSS, and MLX
peak allocation. Alignment timing includes WAV loading and synchronizes Metal
before stopping the timer. Downloads and fixture generation are excluded.

Operating-system file caches are not flushed. RSS is not a complete accounting
of Metal allocations; RSS and MLX peaks overlap and must not be added together.
The monitor samples every 100 ms; lifetime RSS and MLX counters complement it.
Models run serially, with a bounded MLX allocator cache. The default guard stops
at less than 1 GiB available system memory, more than 8 GiB process-tree RSS,
more than 1 GiB additional system swap-out, or a five-minute worker timeout.
Other applications can influence system-wide memory and swap measurements.
Guard overrides are available through `--help`.

Every run produces:

- `summary.json`: model revision, hardware context, timings, and memory metrics.
- `inputs/`: normalized speech and matching transcripts.
- Per-case `result.json`, `monitor.json`, `run.log`, and raw word timestamp JSON.
- Per-case `review.html`: audio playback, word highlighting, and click-to-seek.
- Per-case `preview.srt` / `preview.vtt`: grouped subtitle previews for inspection.

Timestamp checks cover finite/in-range ordering, transcript correspondence,
zero-duration words, and overlap counts. They are not accuracy scores. Synthetic
speech has no human-annotated word boundaries; listen to the review artifacts
for drift and pause handling. Benchmark real recordings and supported languages
before drawing production-quality conclusions. The pause fixture records
synthesized phrase extents, not phonetic word-boundary ground truth.

## References

- [Official Qwen model](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B)
- [MLX runtime and alignment API](https://github.com/Blaizzy/mlx-audio/tree/main/mlx_audio/stt/models/qwen3_asr)
- [8-bit MLX weights](https://huggingface.co/mlx-community/Qwen3-ForcedAligner-0.6B-8bit)

# Qwen3 forced-alignment baseline

Measured on 2026-12-15 using the MLX 8-bit checkpoint, targeting Apple Silicon
with 16 GB unified memory. Audio is synthetic English system speech with an
exact supplied transcript. No transcription model runs alongside the aligner.

Each case uses a fresh process and four alignment calls. The warmed-up figure
is the median of calls two through four. Operating-system file caches and Metal
compilation caches are not flushed between cases.

| Case | Audio | Model loading | First alignment | Warm median | Peak RSS | Peak MLX |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Short | 3.26 s | 0.72 s | 0.194 s | 0.133 s | 1.35 GiB | 1.86 GiB |
| Medium | 23.70 s | 0.74 s | 0.573 s | 0.511 s | 1.41 GiB | 2.18 GiB |
| Longer | 47.63 s | 0.76 s | 0.908 s | 0.862 s | 1.45 GiB | 2.38 GiB |
| Explicit pause | 6.72 s | 0.83 s | 0.215 s | 0.197 s | 1.36 GiB | 1.94 GiB |

RSS is the larger of sampled process-tree RSS and process lifetime peak RSS.
RSS and MLX allocations overlap; do not add them. Downloading and synthesizing
fixtures are excluded from these timings.

An initial compatibility run before this table's run took 2.12 s to load the
model and 2.13 s for its first alignment of the short clip; imports, loading,
and alignment together took 4.57 s. Its warm median was 0.139 s. The difference
illustrates why initial startup and warmed-up measurements must be kept separate.

All four cases retained normalized transcript coverage and passed finite,
ordered, in-range timestamp checks, with no zero-duration or overlapping words.
No default memory, swap, or timeout guard fired. In the pause case, the last
word before the inserted silence ended at 1.60 s and the next word began at
3.60 s, preserving a 2.00 s gap. Synthesized phrase extents are not phonetic
word-boundary ground truth.

These results support testing the 8-bit aligner as a separate subtitle alignment
phase on the baseline memory target. They do not establish accuracy on real
recordings, noisy audio, other languages, inaccurate transcripts, or five-minute
inputs. The optional 4-bit checkpoint has not been benchmarked here. Inspect
word timing with the generated review page before making quality claims.

Reproduce with the commands in [README.md](README.md). Raw measurements and
listening artifacts remain under the ignored experiment data directory.

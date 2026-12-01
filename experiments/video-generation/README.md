# LTX-Video 2B experiment

Isolated Apple Silicon feasibility experiment targeting 16 GB unified memory.
This does not add video generation to Studio or change backend dependencies.
Weights, packages, caches, logs and generated media stay in ignored `data/`.

## Preparation

```sh
python3 experiments/video-generation/benchmark_ltx.py
python3 experiments/video-generation/benchmark_ltx.py --prepare
```

The first command fetches file metadata only. Preparation installs an isolated
runtime, pins the MLX source and model snapshots, and downloads the distilled
LTX-Video 2B 0.9.8 checkpoint, T5 encoder and tokenizer. Existing complete weights
are reused. `--root /path/to/artifacts` relocates downloads and results.

## Corrected continuation comparison

Use this before extending another long chain:

```sh
python3 experiments/video-generation/compare_continuation.py \
  --image /absolute/path/to/start.png
```

The default prompt describes a red toy car rolling right on a wooden table.
Supply `--prompt` for another image. No additional weights or packages are
needed if the original experiment is prepared.

Three guarded workers run sequentially at 768×480, 24 fps, 8-bit T5/DiT and eight
checkpoint-supported sampling steps:

1. Generate one shared 49-frame starting clip with seed 42.
2. Continue from its final image: 49 frames, seed 43.
3. Continue from its trailing 17 frames: 65 frames, seed 43.

Both arms contribute exactly 48 new frames. Each joined comparison is 97 frames
(about four seconds), with its seam at 49/24 seconds. Results are saved under
`data/experiments/ltx-video-2b/comparisons/corrected-v4-TIMESTAMP/`:

- `single-frame.mp4` and `trailing-17.mp4`: compare these side by side.
- `shared-start/`, `single-frame/`, `trailing-17/`: raw clips and measurements.
- `comparison.json`: inputs, numerical profile, schedule and measurements.

Check subject identity, intended motion, camera/background stability and the seam.
Identical seeds do not yield identical noise tensors when window sizes differ.
This comparison measures the entire continuation strategy. Visual quality and
full PyTorch numerical parity are not established by small regression tests.

## Compatibility corrections

Profile `ltx-2b-098-legacy-rope-v4` retains selected corrections audited against
[Lightricks/LTX-Video](https://github.com/Lightricks/LTX-Video/tree/50f0aef1297574a4b29acbdb874e3a363a6d5f2e)
and the downloaded checkpoint/T5 configuration:

- Encoder convolutions use replicated past-only temporal padding. Decoder
  convolutions remain symmetric as required by `causal_decoder=false`.
- VAE PixelNorm uses the reference epsilon, `1e-8`.
- T5 relative-position bucketing uses maximum distance 128. Its gated activation
  uses `gelu_new` (tanh), with a 256-token context and EOS preserved on truncation.
- RoPE retains the pinned MLX port's FP32 calculation and prefix padding. The
  alternative reference-style layout/precision caused repeated bands in the
  controlled experiment and remains available only in diagnostic arms. This
  exception means reference-pipeline parity is not claimed.
- Default timesteps are `[1, .9937, .9875, .9812, .975, .9094, .725, .4219]`,
  followed by zero, without an extra dynamic shift. Decoder timestep `.05` and
  normalized-latent noise scale `.025` match the official distilled configuration.
  Per-channel latent normalization remains enabled, matching reference inference
  (separate from the VAE's internal configuration flag).

This is single-stage inference. The official distilled configuration uses a
spatial upscaler and two passes; this experiment does not implement or claim
parity with that complete workflow. Affine quantization also changes numerics.
`--steps 4` selects a supported-timestep subset for exploratory runs; it is not
the recommended quality baseline. Earlier incompatible results should not be
treated as measurements of the corrected model.

Image conditioning explicitly center-crops to the target canvas with Lanczos.
Temporal prefixes must match the target dimensions and 24 fps. Frame counts
must be `8k+1`. Prefixes are jointly VAE-encoded, hard-conditioned at clean
sampling timesteps, restored after each denoising step and removed from joins.

## Memory and efficiency

Safetensors are read tensor by tensor. T5 and DiT stream one quantized block at a
time; VAE encoder and decoder load only during their active phase. Linear and
embedding weights use group-size-64 affine quantization (4 or 8 bits); VAE linear
weights remain 4-bit and convolutions BF16.

Convolution tiles use real temporal halos, asymmetric for the encoder and
symmetric for the decoder. Decoder residual blocks tile convolutions and
pointwise activations. Output normalization/modulation/convolution are tiled too.
Blocks are evaluated explicitly, obsolete tensors released before decoding and
RGB frames copied to NumPy individually.

Repeated text embeddings are cached as exact BF16 bits under `cache/text/`.
Keys include token IDs/masks, precision, corrected numerical profile, T5 config
and source shard identities. Hits skip T5; writes are atomic. Delete the ignored
cache directory to force recomputation.

Existing per-process allocation/cache limits, independent RSS/available-memory/
swap guards and timeout remain enabled. Other applications can trigger system
guards. No global macOS GPU limit is changed. Run one experiment at a time.

Each successful worker saves `clip.mp4`, `first.png`, `last.png`, `result.json`,
`monitor.json` and `run.log`. Results record revisions, compatibility profile,
actual timesteps, conditioning hashes, time and memory peaks. Guard failures
preserve logs and completed results. Sampled RSS may miss brief spikes.

## Individual runs and chains

```sh
python3 experiments/video-generation/benchmark_ltx.py --run --bits 8 --steps 8
python3 experiments/video-generation/chain_ltx.py \
  --image /absolute/path/to/start.png --prompt 'Describe the motion.' \
  --segments 2 --frames 49 --overlap-frames 17 --bits 8 --steps 8
```

The benchmark supports `--image` or `--conditioning-video` with
`--conditioning-frames`. Chains support output paths, per-segment prompts,
frame counts, overlap, dimensions and seed. Default chains use three 73-frame
segments; continuation windows add overlap context before trimming. There is no
crossfade or interpolation. Joins use the runtime's FFmpeg and explicit CFR timestamps.

Failed chains resume with original arguments plus `--resume --output
/path/to/failed/chain`. Configuration and provenance must match; partial attempts
are archived. Pre-v4 chains cannot resume with corrected numerics, preventing
mixed incompatible segments. Completed chains are left unchanged. The comparison
runner refuses existing outputs and preserves partial results; it has no resume.

## Verification

```sh
data/experiments/ltx-video-2b/runtime/bin/python -m unittest discover \
  -s experiments/video-generation -p 'test_*.py'
```

Requires Metal access. Small synthetic tests use independent scalar/NumPy math
for causal/symmetric convolution, temporal halos, causal 17-to-3 compression,
T5 buckets/activation, PixelNorm and RoPE order. Tests also check exact cache
reuse, quantization, prefix freezing, failure reporting, resume compatibility,
experiment controls and real FFmpeg joins. No full generation or download runs.

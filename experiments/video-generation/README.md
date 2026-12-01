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

## Isolating the v3 visual regression

The v3 comparison produced repeated bands in the initial clip. Passing numerical
unit tests did not establish visual validity. Use the following diagnostic before
running any more continuation chains:

```sh
python3 experiments/video-generation/isolate_regression.py \
  --image /absolute/path/to/start.png
```

Five independent guarded workers generate 49 frames each at 768×480, 24 fps,
8-bit weights and seed 42, using the same image and prompt:

| Arm | RoPE | Sampling | Other numerics |
| --- | --- | --- | --- |
| `legacy-baseline` | Earlier port | Earlier shifted 4 steps | Earlier port |
| `rope-only` | Reference layout/precision | Earlier shifted 4 steps | Earlier port |
| `schedule-only` | Earlier port | Checkpoint 8 steps | Earlier port |
| `rope-and-schedule` | Reference layout/precision | Checkpoint 8 steps | Earlier port |
| `v3-control` | Reference layout/precision | Checkpoint 8 steps | All v3 changes |

The first four arms form a controlled 2×2 comparison. The fifth shows the current
regression. If the first four are coherent but the fifth is corrupted, investigate
other v3 changes next. The schedule treatment includes both timestep spacing and
step count; the RoPE treatment includes layout and precision. This diagnoses those
change groups, not their individual subcomponents. Legacy behavior is exposed only
for diagnosis, not adopted as a correctness or quality claim.

Output goes to `data/experiments/ltx-video-2b/regressions/TIMESTAMP/`. Open
`comparison.jpg` first. Each arm includes `preview.jpg`, `clip.mp4`, measurements
and logs. Previews include frames zero, one and later samples, so the conditioning
frame cannot hide corruption in generated frames. Actual timesteps and treatment
settings are recorded in each result; `experiment.json` records input and code
hashes. Legacy and v3 text embeddings have separate cache keys.

Nothing is downloaded. Existing memory guards remain active. Only these five
short clips run; there is no chaining. To resume after failure, repeat the command
with `--resume --output /path/to/failed/experiment`. Matching completed arms are
reused, incomplete attempts archived and changed inputs/code rejected. Review the
videos before interpreting completion as success.


## RoPE regression result and v4 follow-up

The controlled experiment produced coherent scenes with the earlier RoPE under
both schedules. Changing RoPE alone caused severe smearing; combining it with the
checkpoint schedule caused the repeated vertical bands seen in v3. This isolates
the regression to the RoPE change group, without distinguishing layout from
precision. The eight-step schedule itself did not produce the corruption.

The default v4 pipeline restores the earlier RoPE while retaining eight-step
checkpoint sampling and the other text/encoder/decoder corrections. Those other
corrections still need visual validation with the restored RoPE. Run the short
continuation comparison again; it writes a fresh `corrected-v4-TIMESTAMP` folder.
Old results are preserved and incompatible chains cannot be resumed across the
profile change. Do not interpret passing unit tests as validation of video quality.

## Three-scene base-clip quality validation

Before adding Studio integration, check whether identity and camera drift occur
across different subjects. This suite generates three independent clips, without
continuation or blending:

```sh
python3 experiments/video-generation/validate_quality.py
```

Cases are a rolling toy car, a seated cat turning its head, and a swinging
pendulum. All use 768×480, 49 frames at 24 fps, 8-bit T5/DiT, eight checkpoint
steps and seed 42. Prompt and input image differ by case; numerical settings stay
fixed. One seed per scene is a small screening test, not a statistical benchmark.

Starting images are local artifacts under
`data/experiments/ltx-video-2b/inputs/quality-validation-v1/`, with names
`toy-car.png`, `cat.png` and `pendulum.png`. Generated images are not committed.
Use `--inputs /path/to/images` to supply your own set with these filenames.
The runner validates that all images exist before starting. Existing model
weights/runtime are reused; this command does not download or generate images.

Outputs live under `data/experiments/ltx-video-2b/quality/TIMESTAMP/`:
`comparison.jpg` shows sampled frames from all three scenes; each case has a
`clip.mp4`, `preview.jpg`, first/last PNG, logs and measurements. `quality.json`
records image hashes, prompts, code hashes, numerical settings and scene-specific
review criteria. Watch the videos as well as the sampled frames: previews alone
can miss flicker or brief artifacts.

Review intended motion, subject identity/geometry, fixed background/camera,
lighting stability and introduced objects. Rendering completion leaves
`visual_review` as `pending`; the runner does not assign an automatic quality
score. Every case retains the existing independent memory guards and timeout.

For an interrupted run, repeat the command with `--resume --output
/path/to/quality/run`. Matching completed cases are reused and incomplete attempts
are archived. Changed images, prompts, settings or implementation reject resume.

## Latent upscaling and refinement experiment

```sh
python3 experiments/video-generation/upscale_ltx.py
```

Defaults to the prepared pendulum image and 25 frames (about one second).
`--case cat` tests fine fur detail; `--frames 49` increases duration after the
short workload proves its memory fit. Starting images come from the quality suite.
The command downloads only the pinned spatial upscaler if missing, reusing the
existing runtime and video checkpoint. Generated artifacts remain ignored.

The experiment compares three outputs from one base latent sample:

1. `base/clip.mp4`: 768×480, seven first-pass checkpoint steps.
2. `lanczos-720p.mp4`: FFmpeg resize from lossless base RGB frames.
3. `refined/clip.mp4`: learned latent upscaling, three refinement steps and 720p export.

The official spatial upscaler doubles both latent dimensions. **Refinement and
VAE decoding therefore run at 1536×960**, followed by a resize to 1152×720.
An exported 720p file does not mean inference has 720p memory requirements.
The existing per-process GPU/RSS limits, available-memory/swap guards and timeout
remain enabled. A guard stop is an experimental result, not a reason to raise
system memory limits. No long chain is generated.

The MLX adapter loads the upscaler's convolutions and normalization weights in
BF16. It retains zero-padded temporal convolution halos, GroupNorm across the
complete temporal/spatial volume, reference pixel-shuffle order and per-channel
latent normalization. Global GroupNorm is not approximated by framewise
normalization. AdaIN matches the reference latent channel statistics using
sample standard deviation; an epsilon protects a degenerate constant input.

Base normalized latents are saved before decoder noise, avoiding an MP4
re-encoding step for latent upscaling. Refinement noises those latents to the
first second-pass timestep, re-encodes the original conditioning image at native
size, hard-conditions that image at clean timesteps, and restores its tokens after
every step. Base, refinement and decoder seeds are recorded. This uses the
working pinned-port RoPE, phase-separated loading and quantized transformer;
full reference-pipeline numerical parity is not claimed.

`refined/phases.json` records time and MLX peaks for upscaling, image encoding,
text encoding, refinement, native decoding and export. `experiment.json` records
input/model/code hashes, settings and completed stage results. `comparison.jpg`
shows sampled frames; `detail-crops.jpg` shows the same crop coordinates from all
three outputs. Both 720p candidates use CRF 18 and identical frame counts/FPS.
Inspect actual videos for flicker, geometry changes, introduced details and camera
movement. Preview sheets and successful execution do not establish quality.

Resume a failed run with the original arguments plus `--resume --output
/path/to/upscaling/run`. Matching base latents are reused; failed refinement
attempts are archived. A failed refinement worker restarts its upscaling and
refinement phases. Changed inputs, implementation or latent contents reject
reuse. Earlier completed MP4-only experiments do not contain the required base
latent checkpoint and cannot be substituted for this first pass.

## Recovering a high-resolution decoder memory stop

A refinement that stops after `VAE: loading only decoder` can retain a completed
`refined/latents.safetensors` checkpoint. Inspect the phase log before repeating
generation. The decoder now tiles every inner convolution, including those inside
residual-block halos. Each convolution evaluates a single output frame from its
receptive field. High-resolution residual and final activation tiles use a
single-frame core; cropped output tiles own their buffers rather than retaining
larger halo views. Real neighbouring frames and full conditioning are preserved.

To retry only decoding/export using saved refinement latents:

```sh
python3 experiments/video-generation/decode_upscale.py \
  --source /path/to/failed/upscaling/run
```

This explicit recovery mode validates generation metadata, input/model hashes,
base latent provenance and saved refinement shape. It preserves the original
run and creates a new `decoded-TIMESTAMP` comparison folder. The recovery report
keeps original generation provenance separately from current decoder code hashes.
It bypasses base generation, latent upscaling, conditioning encoding, T5 and
refinement. Existing memory guards remain enabled. Decoder seeds, resolution and
frame count are retained. Full-resolution memory fit must still be measured.

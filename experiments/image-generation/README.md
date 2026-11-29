# Image generation experiments

Standalone model downloads, quality suites, conversion checks, upscaler tests
and engine comparisons. These are experiments, separate from project setup and
development commands in `scripts/`. Production code must not import this folder.

Models, virtual environments, reports, galleries and generated images stay under
the Git-ignored `data/model-tests/` tree. Moving this toolkit does not move or
modify those assets. The scripts currently target the Apple Silicon/MPS machine
used for the original experiments; application CUDA support is separate.

## Entry points

| Command | Purpose |
| --- | --- |
| `download_models.py` | Download pinned GGUF/base assets and prepare the Quanto INT8 encoder |
| `benchmark_diffusers.py` | Low-level Diffusers encode/generate workers; supports JSON jobs |
| `benchmark_mlx.py` | Verify/convert Q8 weights and benchmark MLX diffusion/native VAE |
| `run_suite.py` | Shared JSON suite command for either engine |
| `compare_engines.py` | Match noise, conditioning, FP32 Euler schedule and decoder |
| `compare_resolutions.py` | Compare portrait resolutions and three upscaling methods |
| `upscale.py` | Shared tiled SPAN/RealESRGAN comparison with Lanczos |

`_suite.py`, `_mlx_suite.py` and `_reviews.py` are internal reporting/orchestration
helpers. Prompt definitions belong in `suites/`, rather than separate scripts.
Every public entry point supports `--help` without loading models.

## Download and prepare

From the repository root:

```bash
python3 experiments/image-generation/download_models.py
python3 experiments/image-generation/benchmark_mlx.py --convert-only
```

The downloader prepares and verifies the INT8 encoder before downloading the
image transformer; its temporary full-precision encoder copies are removed by
the original download workflow. MLX conversion requantizes GGUF Q8 to MLX affine
Q8; it is not a lossless format change. The isolated runtime versions, revisions
and checksums remain pinned in the experiment scripts.

## Run a quality suite

Inspect prompts first; `--list` creates no files, installs nothing and loads no
models:

```bash
python3 experiments/image-generation/run_suite.py --engine mlx --suite styles --list
python3 experiments/image-generation/run_suite.py --engine mlx --suite styles
python3 experiments/image-generation/run_suite.py --engine diffusers --suite diffusers_styles
python3 experiments/image-generation/run_suite.py --engine mlx --suite styles --only watercolor anime --seeds 42 123
```

Built-in suites:

| Suite | Contents | Defaults |
| --- | --- | --- |
| `styles` | Eight MLX-tested cases: six styles and two non-sexual adult figure studies | 768px, seed 42 |
| `diffusers_styles` | Original eight-case Diffusers quality suite | 512px, seed 42 |
| `figure_studies` | Original six adult figure/editorial cases with review sheets | 512px, seeds 42/123/2026 |
| `portrait` | Portrait prompt used for resolution and engine comparisons | 768px, seed 42 |
| `cafe` | Two people with specified clothing colors, cup and book | 512px, seed 42 |

All default to nine steps. `--suite /absolute/path/custom.json` accepts another
suite with the same schema. `--size`, `--steps`, `--seed`, `--seeds`, `--only`,
`--bundle` and `--output` override the defaults. The single-image benchmarks also
accept their original low-level options.

Suites encode all pending prompts first, release the encoder, then share a
single diffusion-model load. Multi-seed runs produce review/consistency CSVs;
existing scores are retained. MLX uses its native noise, schedule and VAE here;
this is different from the matched engine diagnostic below.

## Resume old or interrupted runs

Use the same suite, settings and the previously printed output folder:

```bash
python3 experiments/image-generation/run_suite.py --engine mlx --suite styles \
  --output data/model-tests/mflux-z-image/results/styles-20261127-144332
python3 experiments/image-generation/run_suite.py --engine diffusers --suite diffusers_styles \
  --output data/model-tests/z-image-turbo-nsfw-v2-q8/results/styles-20261127-090824
```

The original single-seed suite layouts and metadata remain compatible. Results
with different settings are not silently reused. To resume the original figure
study evaluation, use `--suite figure_studies --engine diffusers` and its original
output folder. Helpers retain completed files on failure or interruption.

## Compare engines

Reuse an existing Diffusers result containing `benchmark.json`, `image.png` and
`prompt.safetensors`:

```bash
python3 experiments/image-generation/compare_engines.py --suite cafe --dry-run
python3 experiments/image-generation/compare_engines.py --suite cafe
python3 experiments/image-generation/compare_engines.py --reference /absolute/path/to/reference --size 768
```

`--suite cafe` replaces the old dedicated café launcher: it finds the newest
matching saved Diffusers reference. For a multi-case suite, also select `--case`.
If no reference exists, generate it with `run_suite.py --engine diffusers` first.
`--dry-run` selects and prints a reference without starting inference or creating
an output directory.

Matching the seed alone does not match noise across engines. The controlled
comparison saves identical starting noise, prompt embeddings, sigma nodes,
model timesteps and FP32 Euler updates; both final latents use the same FP32
Diffusers VAE. Requantization and internal arithmetic still differ. This is a
quality diagnostic, not a speed comparison of default optimized paths.

## Upscaling and resolution comparisons

```bash
python3 experiments/image-generation/upscale.py --source /absolute/path/to/completed/suite --model span --list
python3 experiments/image-generation/upscale.py --source /absolute/path/to/completed/suite --model span
python3 experiments/image-generation/upscale.py --source /absolute/path/to/completed/suite --model realesrgan
python3 experiments/image-generation/compare_resolutions.py --dry-run
python3 experiments/image-generation/compare_resolutions.py
```

The common upscaler reads both Diffusers and MLX suite formats. Original images
are retained. Separate style/figure-study upscale wrappers are no longer needed.
The resolution comparison reads the portrait prompt and sizes from
`suites/portrait.json`, then builds its native/Lanczos/SPAN/RealESRGAN gallery.

See [RESULTS.md](RESULTS.md) for the original measurements and limitations, and
[the application documentation](../../docs/image-generation.md) for production
image generation. Do not commit model weights, virtual environments or outputs.

## Lightweight checks

```bash
python3 -m unittest discover -s experiments/image-generation/tests -v
```

These checks use only Python's standard library. They verify isolated CLI use,
suite validation, multi-seed forwarding, stage ordering, cached resume, and both
upscaler report layouts without loading a model or downloading anything.


## NSFW Q8 + ControlNet inpainting experiment

This is an isolated quality/memory experiment, not an app backend change. It
reuses the installed MLX NSFW v2 Q8 transformer, VAE and Quanto INT8 encoder.
It downloads only the public **Fun ControlNet Union 2.1 Lite 2602 8-step**
checkpoint (~2.02 GB), pinned to an immutable revision and SHA-256 in
`benchmark_inpainting.py`. No full-precision base transformer is downloaded and
installed model files are read only. The encoder runs and exits before inference. Each heavy phase takes the same
image-worker lock as the app, refusing to compete with an active image job.
For consistent memory measurements, leave other model tasks idle; the app itself
does not need to run. `make native-stop` can free its loaded model memory first.

Inspect the plan without downloads or GPU work:

```bash
python3 experiments/image-generation/benchmark_inpainting.py --dry-run
```

Run the bottle comparison using the **latest saved inpainting source and mask**:

```bash
python3 experiments/image-generation/benchmark_inpainting.py
```

The default product prompt replaces the selected bottle with a Coca-Cola bottle.
Check `--dry-run` selects the intended saved image; use `--generation UUID` to
select a particular record, or `--source /path/source.png --mask /path/mask.png`
for your own case. Masks must match the oriented source dimensions: white edits,
black preserves. Inputs are center-cropped together to the working square.
The default is **512×512, eight steps, seed 42**, with three outputs:

- Current-style latent blending at full strength, without ControlNet.
- Genuine ControlNet inpainting at control scale 0.65.
- Genuine ControlNet inpainting at control scale 0.9.

All use the same prompt, working source/mask, base model and noise seed. The
ControlNet condition is **33 channels: zero structural-control latents (16),
inverse keep-mask (1), and VAE latents of the masked normalized source (16)**.
Masked normalized pixels are zero/midgray, not black RGB. This follows the
[VideoX-Fun conditioning reference](https://github.com/aigc-apps/VideoX-Fun/blob/98fffa929bb373edcbfa3620e9aa05cd65a53103/videox_fun/pipeline/pipeline_z_image_control.py).
It does not use MFLUX's structural-control helper that pads the extra channels
with zeros. The Lite architecture is checked strictly (three main blocks at
base layers 0/10/20, plus two refiner blocks); partial weight loading is rejected.
The adapter is quantized to affine Q8 **before** sharing base-model modules, so
existing quantized base weights are not quantized twice. Compare `--control-bits 0`
for BF16 adapter weights if desired; that needs more memory. This is an additional
quantization experiment, not evidence that Q8 and BF16 control quality are equal.

Results go to `data/model-tests/z-image-controlnet-inpaint/results/<timestamp>/`:
`index.html` shows source, mask, baseline, both controlled edits and raw predictions
before final compositing. Reports record exact input/checkpoint/code hashes,
package versions, timings, sampled process RSS, MLX peak allocation and system-wide
swap delta. RSS and Metal overlap and must not be added together. `review.csv`
keeps manual scores across reruns. Passing the pixel-preservation check is not a
visual-quality pass: inspect complete object shape, cap/neck, opacity, seams,
lighting, label and instruction fidelity. The bottle case does **not** establish
adult-content quality; use appropriate user-supplied inputs and `--prompt-file`
for additional subject cases with the same provenance and review process.

```bash
# Download and verify the adapter without inference:
python3 experiments/image-generation/benchmark_inpainting.py --download-only

# Higher-resolution comparison after checking the 512px run's memory report:
python3 experiments/image-generation/benchmark_inpainting.py --size 768 --seeds 42 123

# Resume: repeat identical settings and select the printed output directory:
python3 experiments/image-generation/benchmark_inpainting.py --output /absolute/path/to/run

# A different input/prompt, with model assets at a non-default location:
python3 experiments/image-generation/benchmark_inpainting.py \
  --assets /path/to/apple/models --source /path/source.png --mask /path/mask.png \
  --prompt-file /path/prompt.txt
```

Completed cases survive failures, timeouts and Ctrl+C. Changing inputs, settings
or worker code requires a new output directory. Each heavy inference case gets
its own process, so timings include its own model load separately from denoising.
The adapter is a standard control model, **not** an NSFW-specific ControlNet;
compatibility and retained subject capabilities of the NSFW base remain things
to evaluate rather than assumptions.

The experiment wiring tests do not download models:

```bash
python3 -m unittest discover -s experiments/image-generation/tests -v
# Optional tiny CPU tensor check with the installed MLX environment:
data/image-generation/cpython-312-darwin-arm64/apple/mlx/bin/python \
  -m unittest discover -s experiments/image-generation/tests -p test_inpainting_context.py -v
```


### Compare inward feathering of saved inpainting results

After the ControlNet experiment completes, run:

```bash
python3 experiments/image-generation/compare_inpaint_feather.py
```

This reuses the latest run’s completed ControlNet raw predictions. It performs
CPU-only compositing with existing NumPy/Pillow; no model loading, GPU inference,
or downloads. It compares hard masking against 2, 4, 8, and 16 pixel inward
feathers at the saved working resolution. Every pixel outside the painted mask
must remain identical to the source.

The printed `feather-<timestamp>/index.html` contains full images, boundary
close-ups, and alpha maps for both control strengths. `report.json` records
preservation checks and input/output hashes; `review.csv` holds manual scores.
The saved predictions and original run are preserved. Feathering may soften the
halo but can reintroduce the old object at the boundary; inspect both effects.
It cannot repair missing geometry or generate a better replacement.

```bash
# Inspect selected inputs without creating files:
python3 experiments/image-generation/compare_inpaint_feather.py --dry-run

# Choose an earlier run or a single case:
python3 experiments/image-generation/compare_inpaint_feather.py \
  --run /absolute/path/to/run --cases control-42-0.65 --widths 0 2 4 8 16
```


### Compare colour matching before compositing

```bash
python3 experiments/image-generation/compare_inpaint_colour.py
```

This CPU-only experiment reuses the latest completed ControlNet predictions;
no models, generation or downloads. For each case it compares the unchanged
prediction with a median RGB offset and a locally smoothed RGB correction, each
with 0, 2 and 4 pixel inward feathering. The colour estimate uses only source and
prediction pixels in a 16px ring **outside** the painted mask. Corrections fade
to zero over 32px **inside** the mask; a local Gaussian estimate uses sigma 24px
and falls back to the median offset where samples are sparse. All dimensions
are in working-resolution pixels.

These methods do not identify background versus foreground. Corrections can tint
parts of the new object near the boundary; inspect colour fidelity as well as
seams and old-object ghosting. This does not repair replacement geometry.
The mask never expands, and unpainted output pixels are checked for exact equality.

The printed `colour-<timestamp>/index.html` contains full comparisons, close-ups
and sampling-ring images. Reports include estimates, hashes, versions and
preservation checks. Manual scores in `review.csv` survive identical reruns.
Use `--run /absolute/path/to/run`, `--cases control-42-0.65`, `--output /path/to/new/folder`
or `--dry-run` as needed. Existing input images remain unchanged.


### Compare crop/context and generation-mask expansion

```bash
python3 experiments/image-generation/compare_inpaint_context.py
```

Uses the latest saved original ControlNet experiment as input and performs four
**fresh** ControlNet generations: full image / crop, each with original / expanded
generation mask. Defaults: seed 42, control 0.65, eight steps, Q8 Lite adapter,
512px inference, expansion 16px and crop context 32px. Expansion and context are
measured at the saved source resolution. Both cropped cases share the same square
crop around the expanded selection plus available context. At image boundaries
padding is limited to available pixels. Crops are resized for inference and then
mapped back to the saved source resolution; identical seeds do not imply aligned
noise in original coordinates across full-image and cropped cases.

The prompt encodes once in a separate process; every generation runs in its own
process with the existing worker lock, timeout and memory/timing reports. The
installed verified adapter, transformer, encoder and VAE are reused. **No downloads
or changes to production behavior.** Expect roughly four generation runs, rather
than the seconds needed by the previous post-processing comparisons.

Final compositing always uses the **original painted selection**, never the
expanded generation mask. Outside pixels must remain exact. Each case compares
hard compositing, 2px inward feathering, and local colour correction with 2px
feathering. Strict preservation can still leave the old object's edge visible;
expanding the generation mask alone does not promise to solve that. Inspect full
images, close-ups, working crops, generation masks and mapped raw predictions in
the printed gallery. `review.csv` preserves manual scores on resume.

```bash
# Inspect the plan without model loading, downloads or output files:
python3 experiments/image-generation/compare_inpaint_context.py --dry-run

# Select saved inputs and/or vary context, expansion or control strength:
python3 experiments/image-generation/compare_inpaint_context.py \
  --run /absolute/path/to/original/run --context 48 --expand 16 --scale 0.9

# Resume completed cases using identical inputs, settings and code:
python3 experiments/image-generation/compare_inpaint_context.py --output /absolute/path/to/context/run
```

Outputs are separate under `data/model-tests/z-image-context-inpaint/results/`.
Hashes bind source/mask, model manifests, VAE weights and experiment/worker code.
Completed cases survive interrupted runs; review the gallery after all four cases.


### Compare explicitly expanded final edit areas

```bash
python3 experiments/image-generation/compare_inpaint_margin.py
```

Reuses the latest crop/context experiment's saved expanded-generation predictions;
no fresh generation, model loading or downloads. Compares final paste margins
**0, 8 and 16 original-resolution pixels** for full-image and cropped cases. Unlike
the previous experiment, the added ring is explicitly editable. Pixels outside
each expanded boundary remain exact; pixels outside the original selection may
now change inside that ring. Original files and production behavior are unchanged.

The gallery shows the original boundary in cyan, added area shaded pink, and final
editable boundary in yellow (yellow replaces cyan where they overlap). Binary
masks are linked. Full images and common close-ups compare hard compositing,
2px inward feathering, and local colour matching with 2px feathering. Inspect cap
completeness, newly changed background, seam, ghosting and bottle colour. Every
margin is limited to the saved generation expansion; the script rejects a paste
mask extending beyond its saved generation mask rather than pretending to generate
new content. Local colour correction can tint foreground near boundaries.

Reports distinguish added editable pixels, actually changed pixels in that ring,
and changes outside the expanded boundary (must be zero). Input/code/output hashes
are recorded. Results go to `paste-margin-<timestamp>/` inside the context run;
`review.csv` keeps manual scores on identical reruns.

```bash
python3 experiments/image-generation/compare_inpaint_margin.py --dry-run
python3 experiments/image-generation/compare_inpaint_margin.py \
  --run /absolute/path/to/context/run --margins 0 4 8 16
```


For a focused native 768px comparison, provide the original 768px source and mask
(rather than the saved 512px normalized pair) and select a single case. To keep
the same relative margins, 16px at 512 becomes 24px at 768:

```bash
python3 experiments/image-generation/compare_inpaint_context.py \
  --size 768 --expand 24 --context 48 --cases full-expand24 \
  --source /absolute/path/to/original/source.png --mask /absolute/path/to/original/mask.png
# Then compare final paste margins using the newly printed run directory:
python3 experiments/image-generation/compare_inpaint_margin.py \
  --run /absolute/path/to/new/context/run --margins 0 12 24
```

Original-resolution overrides require a matching square source/mask pair. The
source paths and hashes are recorded. At 768px the same numeric seed generates a
different-size noise tensor; it is not an identical-noise resolution comparison.


### Compare normal Poisson blending

```bash
python3 experiments/image-generation/compare_inpaint_poisson.py \
  --run data/model-tests/z-image-context-inpaint/results/bottle-768 --margin 24
```

CPU-only comparison of hard paste, local colour correction + 2px feather, and
normal Poisson blending of the **same saved raw prediction**. No dependencies are
installed and no models run. Uses existing NumPy/Pillow; the script can select an
existing project Python automatically. Defaults to latest context run and 24px
margin, which must fit its saved generation expansion.

This implementation solves the discrete four-neighbour normal Poisson problem:
inside the expanded mask, output = prediction + a harmonic RGB correction whose
exterior boundary is original minus prediction. Uses preconditioned conjugate
gradients with an FFT/DST rectangular inverse preconditioner; records iterations,
true relative residual per channel, clipping counts and elapsed time. Residuals
must converge before publishing an output. This is not OpenCV's implementation
and does not mix in the destination's old-object gradients. RGB calculations use
byte/sRGB coordinates, not linear light. A one-pixel protected image border is
required; masks touching the canvas edge are rejected in this experiment.

The expanded ring is explicitly editable. Everything outside it is copied exactly
from the source and verified. Input/code/output hashes and package versions are
recorded. `poisson-<timestamp>/index.html` shows the allowed boundary, full images
and common close-ups; `review.csv` preserves manual scores on identical reruns.
Compare seam quality **and** possible colour drift in the red label/dark cola.
Clipped highlights, altered colour or texture discontinuities remain possible;
solver convergence is not a visual-quality pass. `--dry-run` only prints the plan.


### Compare the actual OpenCV implementations

Run in a separate dependency environment, keeping production packages unchanged:

```bash
uv run --no-project \
  --python data/native/envs/darwin-arm64-py312/backend/bin/python \
  --with opencv-python-headless==4.12.0.88 \
  --with numpy==2.2.6 --with Pillow==11.2.1 \
  python -I experiments/image-generation/compare_inpaint_opencv.py \
  --run data/model-tests/z-image-context-inpaint/results/bottle-768 --margin 24
```

This downloads only the isolated experiment dependencies if missing; no model
weights, inference, GPU use or production dependency changes. All five variants
are recomputed with the same NumPy/Pillow versions: hard paste, local colour
matching + 2px feather, our NumPy normal Poisson solver, actual OpenCV
`NORMAL_CLONE`, and actual OpenCV `MIXED_CLONE`.

RGB arrays are explicitly converted to/from OpenCV BGR. `NORMAL_CLONE` and
`MIXED_CLONE` centre the mask bounding box, so the placement point is the bounding
box centre in original coordinates (not blindly the image centre). A mask copy
is passed to OpenCV, which may mutate it. Inputs and masks are shared across all
variants. OpenCV solves a rectangular region; final pixels outside the allowed
mask are restored to the exact original. Unrestricted OpenCV results are retained
separately for audit, and reports count changes before and after restoration.

The `opencv-<timestamp>/index.html` gallery shows all five methods, boundary
preview, full images, common close-ups and links to unrestricted audit images.
Reports record code/input/output hashes, package versions, clone flags, placement
and timings. `opencv-review.csv` preserves five-method manual scores on reruns.
Normal cloning may shift colour; mixed cloning can transfer old-object structure.
Outside restoration can reveal a seam hidden by unrestricted changes. Judge final
outputs, not just the audit images. Source files and production behavior remain
unchanged. Use `--dry-run` without OpenCV to inspect the input plan.


### Validate the integrated production inpainting path

```bash
python3 experiments/image-generation/validate_inpaint_production.py \
  --source /path/to/source.png --mask /path/to/allowed-edit-mask.png \
  --prompt-file /path/to/prompt.txt --size 768
```

Runs the actual managed pipeline: guided ControlNet generation with outside
latent preservation, CPU SAM2 foreground segmentation, and background-only
harmonization. It uses installed weights and never installs/downloads models or
writes chat/history records. The mask is the full allowed edit footprint, not
just the old object's outline; include room for the new object's shape and shadow.
Source and mask are normalized together to the requested square resolution.

The backend interpreter is selected automatically from the existing native setup.
Default: seed 42, eight steps, strength 1, no upscaling, Apple medium profile.
`--dry-run` prints hashes/settings without dependencies or inference. Use
`--profile apple_large`/`apple_xlarge` only for the corresponding machine.
`--output` can resume identical settings/code; completed reports are not rerun.

The printed gallery retains source, allowed mask, raw prediction, SAM2 foreground,
final original, pixel-preservation and solver reports, and manual review scores.
Passing numerical checks is not a visual-quality pass: inspect seam, object
completeness, colours and prompt fidelity before accepting the result.


## Klein multi-reference adherence

Investigate the missing perfume bottle with a six-case, offline experiment:

```bash
python3 experiments/image-generation/compare_klein_references.py --dry-run
python3 experiments/image-generation/compare_klein_references.py
```

Defaults reproduce the 768×768 setting, four steps and seed 42. The script uses
our saved café/woman/perfume references from `data/model-tests/klein-reference-validation/`
and the already prepared Klein MLX model. It downloads nothing, performs no
upscaling, and writes no Studio/chat history. It reuses the existing native/MLX
Python environments automatically. Avoid running other image or chat inference
while the suite is running; it holds the app's shared image-worker lock.

Cases: bottle alone; woman plus bottle; the original three-reference request;
the same three references reordered with prompt numbers updated; a tightly
cropped bottle reference; and the original request through the installed native
MFLUX editing class/loop. Each runs in a fresh process with the same seed,
resolution, four-step Euler scheduler, and reference-cache setting. The final
comparison shares the production checkpoint importer and prompt template: it
isolates the generation wrapper/encoder lifecycle, **not** importer correctness,
quantization quality or a second backend.

The script prints its results folder and `index.html` gallery, and refreshes the
gallery after each case. `report.json` records the actual images prepared by the
model, their pixel/latent checksums, actual and expected token counts, reference
position IDs at each denoising step, prompt/initial-noise hashes, time and peak
MLX memory. These checks establish that every reference reached denoising;
**they do not establish that the bottle is present**. Score that visually using
`review.csv`. The crop changes context, relative object size and token count;
treat it as a practical diagnostic rather than a perfectly isolated variable.

For a faster initial run, add `--size 512`. Restrict cases using, for example,
`--only three-original three-native-loop`. Resume with the same command and
`--output <printed-folder>`; completed images are reused only when inputs,
settings, model manifest and relevant code match. Interrupted/failed workers
are terminated and completed results remain available.

Custom references can be passed with `--woman`, `--scene`, and `--bottle`.
When changing the bottle, also pass `--bottle-box 0.32,0.15,0.68,0.85` with your
own bottle bounds as fractions of the EXIF-oriented source. The supplied default
box fits our saved perfume image. All exact normalized inputs are retained.

The Klein experiment raises each isolated worker's soft open-file limit to at
least 4096 before importing/loading MLX weights; terminal defaults such as 256
are too low for the checkpoint's roughly 1,500 tensor files. This changes only
the child process, not your shell or system settings. Original failures are
printed even if writing the partial diagnostic report fails. Following a script
fix, use a new default results folder: the resume guard intentionally rejects
results created with different experiment code.


### Follow-up: order × prompt × seed

```bash
python3 experiments/image-generation/compare_klein_references.py --study order-prompt
```

This runs **12 images**: seeds **42, 123, 2026**, each paired across four conditions:

| Reference order | Prompt |
| --- | --- |
| Café, woman, bottle | Original request |
| Bottle, café, woman | Original request with image numbers updated |
| Café, woman, bottle | Same request plus explicit book replacement |
| Bottle, café, woman | Same request plus explicit book replacement |

The explicit addition is identical in both orders: replace the yellow book with
the perfume bottle, hold the bottle rather than a book, and keep it clearly
visible above the table. All conditions use the same three complete references;
there is no crop or native-loop rerun in this follow-up. Defaults remain 768px,
four steps, original outputs without upscaling. This compares order **with its
necessary prompt-number changes**; it does not isolate those two effects.

The gallery includes a seed-by-condition comparison table, and `review.csv`
contains seed/order/prompt columns plus blank scores for bottle presence,
book removal, recognisability, identities and hand placement. Keep those visual
outcomes separate from the automatic conditioning checks. A single seed can
show a difference without establishing a reliable improvement.

Inspect without inference using `--study order-prompt --dry-run`. Set custom
seeds with `--seeds 42 123 2026`, or restrict a condition across all seeds with
`--only bottle-first-explicit-replacement`. Resume using the same study/seeds
and its newly printed `--output` folder. The earlier six-case baseline remains
the default when `--study` is omitted. Run this as a new experiment folder;
previous galleries/results remain intact.

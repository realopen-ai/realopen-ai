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

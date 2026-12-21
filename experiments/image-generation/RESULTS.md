# MFLUX/MLX Z-Image experiment

This is a standalone experiment, not an application backend change. It preserves
the working Diffusers runtime and all source model files.

## Run

```bash
python3 experiments/image-generation/benchmark_mlx.py
```

The default is a 768×768, nine-step image using the latest portrait-resolution
benchmark's saved prompt and seed. To choose a reference explicitly:

```bash
python3 experiments/image-generation/benchmark_mlx.py \
  --reference data/model-tests/z-image-turbo-nsfw-v2-q8/results/portrait-resolutions-20261127-103026/portrait-768
```

Use `--size 256 --steps 1` for a numerical/shape smoke test, not a quality test.
`--convert-only` prepares and validates the transformer without generating.

The script creates an isolated environment at `data/model-tests/mflux-z-image/runtime/`.
Its dependencies are pinned in the script. Model conversion is offline and reuses
the existing fine-tuned Q8 GGUF and VAE; it does not download base-model weights.

## Scope and conversion

The diffusion transformer and VAE execute through MFLUX 0.24.0 and MLX 0.32.2.
The first experiment deliberately reuses the exact saved Quanto INT8 prompt
embeddings from Diffusers. **It does not benchmark an MLX text encoder or a fully
MLX prompt-to-image pipeline.** This isolates the diffusion/VAE engine change.

MFLUX does not directly consume this checkpoint's GGUF layout. The converter:

1. Checks the original GGUF's SHA-256.
2. Dequantizes each tensor on CPU, maps names, splits fused QKV projections, and
   restores padding-token axes.
3. Validates all 521 native transformer parameter names and shapes.
4. Requantizes linear weights into MLX affine 8-bit groups of 64 and writes
   bounded-size Safetensors shards with a conversion manifest and checksums.
5. Strict-loads the converted model before evaluation.

This is **requantization**, not a lossless repacking of Q8_0. BF16 conversion and
MLX affine quantization can change the weights further. Backend RNG and scheduler
implementations can also change output for the same seed. The comparison gallery
therefore supports visual assessment, not pixel-equivalence claims.

Converted weights occupy about 6–7 GB under `transformer-mlx-q8/`. Installation
and conversion require additional temporary disk space. Original files are retained.

## Results

Each run writes `image.png`, `benchmark.json`, and `index.html` to a timestamped
folder under `data/model-tests/mflux-z-image/results/`. A top-level invocation
also writes `runner.json`, measuring worker process time including startup and
conversion-cache verification, excluding dependency installation.

The first 768×768, nine-step run on the 16 GB M3 Air recorded:

| Measurement | Value |
| --- | --- |
| MLX model loading | 1.44 s |
| MLX diffusion + VAE | 134.26 s |
| Earlier Diffusers diffusion + VAE | 167.45 s |
| Peak MLX allocator measurement | 7.60 GB |

The MLX generation stage was approximately 20% shorter in this single comparison.
The Diffusers reference was generated earlier, not in an alternating, thermally
controlled benchmark. These are exploratory measurements, not a general speedup
claim. Memory APIs differ between runtimes: MLX allocation is not total machine
RAM and must not be added directly to RSS or compared unqualified with Metal
"driver allocated" memory.

A native MLX text encoder, additional prompts/seeds, repeated timings, and
quantization-quality comparisons remain separate follow-up experiments.

Upstream implementation: https://github.com/mflux-community/mflux

## Controlled noise and sampling comparison

```bash
python3 experiments/image-generation/compare_engines.py
```

This offline diagnostic uses the installed runtimes and the existing portrait
reference. It performs no dependency installation or model download. Run it after
the normal MFLUX benchmark has prepared its converted weights.

It runs the engines in separate processes to avoid keeping both models in memory:

1. Save the original seed's Torch FP32 noise and the exact Diffusers sigma nodes,
   model timesteps and Euler step sizes in `controls.safetensors`.
2. Run Diffusers with that noise, schedule and the saved Quanto prompt embeddings.
3. Run the same MFLUX transformer with those inputs and explicit FP32 Euler
   updates. This replaces MFLUX's normal BF16 latent updates for the diagnostic.
4. Decode both final latent tensors with the same Diffusers FP32 VAE, compare
   every step's latent tensors, and build an HTML gallery with the earlier images.

The runner verifies identical initial noise and checks that Diffusers used the
saved sigma nodes and timesteps exactly. `comparison.json` records per-step
relative RMSE/cosine and the controlled Diffusers image's pixel difference from
the earlier reference. Controls and prompt embeddings have SHA-256 provenance.

Outputs are under `data/model-tests/mflux-z-image/results/matched-*/`. Optional
`--reference`, `--output`, `--size` and `--steps` select another experiment. The
old reference image is only comparable at its original size/step count.

The normal runs had different RNGs and schedules: the local Diffusers config uses
fixed shift 3, while MFLUX uses a resolution-dependent shift. Matching a seed
alone did not control either. Even with these inputs matched, MLX's affine Q8
requantization and runtime kernels remain different. A result cannot establish
that MLX itself lowers image quality or isolate the effect of quantization.
The explicit FP32 loop and shared decoder are a quality diagnostic, not a timing
comparison of each engine's default optimized path.

### First controlled 768×768 result

The nine-step seed-42 portrait run is saved at
`data/model-tests/mflux-z-image/results/matched-768-20261127/`.

- Initial latent RMSE was exactly zero across engines.
- Diffusers matched the earlier reference image pixel-for-pixel (RGB MAE 0/255).
- Final latent cosine similarity was 0.953598; relative RMSE was 0.304820.
  These measure numerical divergence, **not perceptual quality**.
- Visual inspection found both images detailed and coherent. The matched MLX
  result differed in facial features, contrast and lighting; it did not show an
  obvious loss of detail. One portrait cannot establish general quality parity.

Internal transformer arithmetic/precision still differs in addition to the
requantized weights. Since noise, schedule, Euler precision and decoder changed
together for MLX, this test cannot identify which change improved its appearance.


## MLX-only style suite

```bash
python3 experiments/image-generation/run_suite.py --engine mlx --suite styles
```

This prepares eight new prompts: full-body fashion, coastal landscape with
architecture, glass/metal product photography, watercolor, anime action,
exact-text graphic design, and two non-sexual adult fine-art figure studies
(back view and silhouette, with no visible genital detail).

Defaults are 768×768, nine steps, seed 42. Use `--size 512` for a smaller run,
or `--list` to inspect the prompts without writing files or loading models.
All eight prompts are encoded together with the existing Quanto INT8 encoder.
That process exits before a single MFLUX transformer/VAE load generates the
images sequentially. Existing models and runtimes are required; no downloads
or Diffusers image generation are performed.

This tests native MFLUX noise, schedule and decoder, rather than the controlled
FP32 Euler/shared-Diffusers-VAE diagnostic. Conditioning is still Quanto INT8,
so the entire prompt-to-image pipeline is not MLX-only.

The printed suite folder contains `index.html`, `suite-report.json`, separate
encoding/generation logs, cached conditioning, and images with per-case benchmark
reports. Memory readings are cumulative worker peaks; shared loading time must
not be counted eight times. To resume an interrupted run, pass the same settings
and `--output /absolute/path/to/the/printed/suite`. Completed cases are retained.
No generation was run while preparing this script.

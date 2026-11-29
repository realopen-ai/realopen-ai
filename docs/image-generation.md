# Local image generation

Apple Silicon medium/large/xlarge profiles use the tested Z-Image Turbo v2 Q8
model through MFLUX/MLX. The default is **768 × 768, nine steps**, followed by
**SPAN 4× enhancement to 3072 × 3072**. NVIDIA profiles retain the existing
Diffusers SD-Turbo/SDXL-Turbo defaults. CPU-only and 8 GB Apple profiles remain
unavailable. Model revisions and defaults are configured in `modules.yml`.

## Setup

Enable Image Generation in Settings → Modules and install its model. Selecting
this optional module during setup installs the image runtimes and weights too.
Existing Apple installations should restart the native runtime, then use
**Brain → Tools → Image Generation → Install / repair image model** once.
Explicit model selections keep their own backend. Select the MLX profile model to use the Apple default.

Apple generation uses four isolated environments under
`data/image-generation/<platform-and-python-tag>/apple/`: `encoder`, `mlx`, and
`upscale`, plus CPU-only `blend`. Their pinned requirements are the `apple-*-requirements.txt` files
next to the service. Quanto conditioning requires a different Transformers
version from MFLUX, so the environments deliberately remain separate.

Managed models are in that folder's `models/` directory. Installation pins the
source Hugging Face revisions, verifies the original GGUF and upscaler SHA-256
checksums, strictly converts the transformer to MLX affine Q8, and prepares an
INT8 Quanto text encoder. Source GGUF Q8 and MLX affine Q8 are different formats.
Public downloads do not inherit an account token. New installations can download
all required assets; benchmark folders are not required.

When checksum-verified experimental weights exist under `data/model-tests/`,
installation can reuse the converted transformer, encoder and upscalers. It
hard-links them on the same filesystem, otherwise copies them. It does not move
or delete those experiments. Temporary full-precision encoder copies are removed
after verified conversion; shared Hugging Face cache files remain intact.
Model licenses still apply to their use and redistribution.

## Generation and memory

The agent uses `use_image_gen`; `/imagine` selects the same tool. A prompt and an
optional seed are accepted. The native host handles Metal inference, including
when the API itself runs in Docker.

The Apple pipeline runs these stages sequentially, with each process exiting
before the next model loads:

1. Quanto INT8 text encoding.
2. MLX Q8 diffusion and native MFLUX VAE decoding.
3. Tiled SPAN 4× enhancement.

Only installation downloads models. Generation reads local files with Hub
network access disabled. A shared worker lock serializes installation, generation
and enhancement. Cancellation and timeout release the worker and lock. By
default, the initiating Ollama chat model is unloaded before generation; it
reloads when the agent continues. This can be disabled in tool settings.

The saved image result contains the SPAN output, original image, seed, model,
dimensions and upscaler. The original survives conversation reloads, and image
bytes are excluded from the textual tool receipt sent to the agent. Temporary
chat image results retain their existing temporary-storage behavior. Lens indexes
the displayed generated image.

## RealESRGAN on demand

Open a newly generated image in the chat viewer, then choose
**More → Enhance with RealESRGAN**. This processes the original 768px image,
not the SPAN output. The viewer switches to the RealESRGAN result, offers
**Show saved version**, and downloads whichever version is displayed. Download
the RealESRGAN version to retain it; it does not replace the saved SPAN image.
Closing or changing the image cancels an outstanding enhancement.

Both upscalers use contextual tiles to limit GPU memory. RealESRGAN weights are
installed alongside SPAN, but RealESRGAN inference only runs on explicit request.
The endpoint rejects inputs over 2048 pixels per side or four megapixels to avoid
repeatedly enlarging already-upscaled images. Outputs are capped at 20 MiB.
Older images without a retained original do not expose this viewer action.

## Validation

The production workers completed a real 768 × 768, nine-step Apple Silicon smoke
test using the existing local weights. Separate SPAN and RealESRGAN passes both
produced valid 3072 × 3072 PNGs, and the SPAN result was visually inspected.
Backend tests cover stage ordering, original preservation, cancellation cleanup,
lock release, provider migration, setup registration, and enhancement validation.
The frontend type check and production build passed. Fresh dependency downloads
and fresh model conversion were not repeated during this integration; the
conversion and runtime versions match the earlier validated experiments.
CUDA/Windows/Linux still need their own hardware validation.

## Manual checks

1. Restart the native runtime, then install/repair the image model. Confirm MLX
   appears in the image task picker and is absent from chat/vision pickers.
2. Generate through `/imagine` and an ordinary image request. Confirm progress
   passes through encoding, generation and SPAN enhancement.
3. Download the result: default dimensions should be 3072 × 3072. The retained
   original should be 768 × 768.
4. Reload the chat, open the image and select RealESRGAN. Confirm another
   3072 × 3072 image appears; switch back to SPAN and download both versions.
5. Close the viewer during enhancement, then try again. No worker should remain
   stuck holding the queue lock.
6. Stop generation and start a new one. Check that memory is released and the
   next request can start.
7. Generate offline after installation. Existing weights should suffice.
8. Find the saved generated image through Lens. Temporary chats should keep
   their existing save/discard behavior.

Diagnostics are written to `data/logs/image-generation.log`.

## Studio and image library

Open **Studio** from the sidebar for direct generation without an LLM tool call.
Studio is a single compact view: prompt and source settings on the left, a live
preview and recent generations on the right. **Workspace → Images** keeps only
the Lens library for browsing and searching saved images. Studio exposes
installed models and their readiness, prompt history, square/portrait/landscape
presets, custom dimensions, steps, random/fixed seeds, and supported enhancement
choices. Apple defaults remain 768×768, nine steps and SPAN. Original-only and
RealESRGAN are selectable for an individual direct generation.

**Image-to-image:** switch Studio from **Text** to **Image**, upload a PNG, JPEG
or WebP, or use the current result's original. Describe the complete desired
result and choose **Change strength** (10–100%, default 60%). Lower values retain
more of the source; higher values change it more. This is guided regeneration,
not a guarantee of precise edits or identity preservation. The source is
center-cropped to the selected output aspect ratio before inference. Very low
strength may need more steps; the UI and server reject combinations with no
usable generation steps. MLX's inverse strength convention is translated by the
worker so the control has the same direction across providers.

The oriented, center-cropped working source is retained as `source.png` alongside completed direct
generations; history restores its strength and input for reruns and variations.
The original pre-upscale _output_ remains `original.png`. A new upload stays in
memory until generation finishes and must be reselected after reloading an
unfinished draft. Source inputs are limited to 20 MiB and 16 megapixels;
transparency is composited on white. Existing text-to-image defaults and SPAN
upscaling remain unchanged, and no additional model download is needed.

In chat, `use_image_gen` accepts a 1-based `reference_image` from the current
turn, or a `lens_image_id` returned by `search_images` in that turn, plus optional
`strength`. The agent receives only those authorized sources; it cannot request
arbitrary paths or URLs. Ask it to transform an attachment or to find a saved
image first, then transform that result. The generated result retains its mode
and strength metadata.

**Inpainting:** after selecting a source, enable **Edit only the painted area**.
Paint over the object to replace with a little space around its edges. Pink
means editable; unpainted pixels are protected. The editor includes Paint,
Erase, brush size, Undo stroke and Clear mask. Describe the desired result and
surroundings in the prompt; start around 85% change strength for a replacement.
A mask is required and an empty mask is rejected before generation.

The mask uses white for edits and black for preservation, in the full oriented
source's coordinates. It is cropped and resized with the source. MLX blends the
noised original latents back outside the mask at each denoising step; Diffusers
uses its inpainting pipeline. Both workers composite the source pixels outside
the mask back into the generated output before upscaling. Choose no upscaler
when checking exact pixel preservation; SPAN/RealESRGAN can alter pixels during
enlargement. This approach reuses the installed models and requires no new
weights. The mask restricts where changes occur, but exact logos and seamless
object replacement still depend on the model and prompt.

Completed direct generations retain `mask.png`, `source.png`, mode `inpaint`,
and strength. Reload, rerun and variation reuse both saved inputs. A mask for an
unfinished draft remains in memory and must be repainted after reload. Chat can
use a source attachment or authorized Lens result plus an explicitly attached
black-and-white mask selected by `mask_reference_image`; the agent cannot
invent a selection mask or edit without one.

Manual check: upload a bottle photo, paint the bottle and a narrow margin,
request a red-labelled cola bottle, choose a fixed seed and no upscaler, and
generate. Verify the unpainted surroundings, reload and rerun, then change the
mask using Erase/Undo/Clear. Clearing the mask should disable generation. Upload
an invalid or differently sized mask through the API/chat tool and confirm it
is rejected before inference.

**Enhance prompt** uses the configured local chat model (or the profile's local
chat default when chat uses a cloud provider). It makes one bounded rewrite,
without tools, and unloads the model after replying. The suggestion is editable:
Apply replaces the prompt, Discard leaves it alone, and Undo restores the original
until you edit the applied prompt. It never starts generation or changes its
settings. Changing the source prompt or cancelling discards an in-flight response.
The rewrite targets English descriptions while retaining text intended for the
image in its original language. Review subject counts, positions, colors and
wording before applying; a small model can still change details. No additional
model download is introduced. Suggestions and Undo are temporary; only the applied
prompt is saved with the draft and any subsequent generation.

Server-side limits constrain dimensions to multiples of 16 on MLX (8 on
Diffusers), 256–1024 pixels per side, and 1–20 steps. The 16 GB Apple profile is
limited to 768×1024 source pixels, so portrait/landscape requests fit its budget;
larger profiles permit 1024×1024. Unsupported controls are not offered.

Generation streams actual stage progress and elapsed time. Cancel, leaving
Studio, or reloading cancels an active request. Completed results persist across
reloads, with original/enhanced downloads, a comparison slider, seed-preserving
reruns and random-seed variations. The compact history strip stays visible
beside the preview.

Direct generation metadata lives in the `image_generations` PostgreSQL table;
original/enhanced PNGs and preview thumbnails live in
`data/image-generations/<generation UUID>/`. Back up both the database and that
folder. Completed generations are separate Lens sources linked by
`generation_id`; no chat message or fake conversation is created. Lens labels
them “Created in Studio” and links back to the saved Studio result.

The additive Alembic migration `b4d19f287c60` follows `abc690ab4e21`. Native startup
applies migrations; restart the native app before using the new page. Failures before publication do not create a history entry. Cancellation during
commit may still finish publication; completed image files are retained in that
case. Unpublished staging files are cleaned safely.

## Experimental benchmarks

The standalone testing toolkit lives in [experiments/image-generation](../experiments/image-generation/README.md), separate from development/setup scripts. Its [measurement notes](../experiments/image-generation/RESULTS.md) describe the original comparisons and limitations. Production code does not import experiment helpers.

## Guided inpainting on Apple Silicon

Masked edits use the pinned Lite 2602 eight-step ControlNet, not ordinary masked
image-to-image sampling. The 33-channel conditioning contains structural zeros,
the inverse keep mask, and VAE latents of the masked source. Unpainted source latents
are anchored at every denoising step to constrain surrounding geometry. The adapter is
strict-loaded and quantized before sharing base modules. Strength changes the
starting noise/time step; it is not silently ignored. The native runtime exposes
inpainting version 3 so an old host cannot silently use the former implementation.

The install/repair action prepares the isolated CPU blend runtime and verifies
or downloads the pinned public adapter. Existing experimental adapters are reused
without deleting them. Runtime generation never downloads weights.

After guided generation exits, CPU-only SAM2.1 Hiera Tiny estimates the generated
object boundary using the user's selection bounding box. Its pinned 156MB
checkpoint and preprocessing configuration are checksum verified and installed
alongside the editing adapter. It uses the existing Torch/Transformers runtime
on CPU in a new subprocess, so generation and segmentation do not overlap.
Preprocessing follows the pinned SAM2 square 1024px bilinear/ImageNet recipe;
no Torchvision or remote Python code is required. Low-confidence predictions
are not used to anchor foreground colours.

A separate CPU blend stage holds generated foreground colours exactly and solves
a Poisson correction on the remaining background, with a narrow background-only
transition at the edit boundary. It does not borrow the old object's texture.
The source remains exact outside the displayed selection. Segmentation remains
an estimate: inspect complex scenes and very fine edges. Full selections use
the generated result directly; canvas-edge selections use padded boundaries.

In the mask editor, **Expand edit area** visibly enlarges the pink selection by
about 3% of the shorter source side per click (24px at 768px). It is undoable.
That displayed selection is saved and is the actual allowed region; the backend
does not silently enlarge it. Paint enough space for the complete replacement
and its shadows. Pixels outside the selection are checked for exact preservation
before upscaling. Upscaling may alter all pixels, so select **Original** when
checking preservation. New inpainting selections and masked API/chat requests with omitted strength
start at full change strength;
lower it for refinements rather than wholesale replacement.

Validation on the Apple Medium runtime used eight steps, seed 42 and no upscaler:
a 768px clear-glass cola bottle replacement, a 512px cobalt vase replacement,
and an independently generated 512px lighthouse recolouring. The saved original
outside each allowed region was byte-exact; blending also preserved the protected
generated foreground exactly. A wider vase selection resolved shoulder clipping
seen with the old bottle-shaped selection. The review gallery and raw predictions
are retained under `data/model-tests/inpainting-validation/results/20261128-guided/`.
A plain-background object-removal example is also retained: the bottle is removed,
but the generator can introduce wall texture. Colour blending cannot guarantee
identical texture in newly generated areas. Segmentation candidates covering
substantial lengths of three selection-box edges are treated as uncertain
background rather than a protected object; a grounded object may meet one edge.

Manual checks:

- Replace a selected object with a differently coloured object. Paint the complete
  intended footprint and shadow; use full strength for a full replacement.
- Use **Expand edit area**, then **Undo stroke**. The displayed pink area should
  enlarge and restore exactly; the submitted edit region must match it.
- Inspect **Original** against the source outside the selection, including with a
  selection touching the canvas edge. Upscaled comparisons do not test exactness.
- Recolour an object in a different scene, checking object colour and background
  continuity. Inspect glass, fine edges and complex backgrounds closely.
- Try lower strength for a refinement, cancel during editing, and reload a
  completed result. Verify cancellation clears the worker and completed originals
  and masks remain available in history.

## Studio lifecycle and input consistency

Studio validates restored draft fields against the current model configuration,
then applies the same candidate-specific start guard to Generate, Rerun and
Variation. Prompt enhancement, source reads, installation and saved-result
restoration block generation. Removing `?generation=` clears the old selection;
missing results show an error instead of retaining another image. Old
`/workspace/images?generation=…` links redirect to Studio. Draft writes are
slightly debounced and streamed saved-result objects are validated at runtime.

The mask editor shows the centered generation crop with transparency on white.
The caption identifies its dimensions. Canvas, expansion and undo buffers are
bounded by the generation resolution, rather than the uploaded photo resolution.
Changing dimensions clears an unsaved selection so it can be repainted in the
new crop. Source and mask EXIF orientation are applied before cropping. API/chat
masks may match either the oriented source or the working canvas; saved sources
and masks use the normalized working canvas. Sources and masks are transformed
once per trust boundary, then internal calls reuse validated bytes. Host inputs
remain independently validated; no client-provided normalization flag is trusted.

Output PNG dimensions and seeds must match the request and worker metadata.
Masked originals must preserve every outside pixel and must change at least one
inside pixel. The latter detects unchanged results, not instruction fidelity or
image quality. Full-canvas masks still use guided generation but skip semantic
segmentation and compositing. Very small painted regions are retained by the
same maximum-occupancy pooling in both ControlNet and source-latent preservation.

Generation publication shields the database commit from request cancellation.
Files are removed on failures before commit starts. After a commit attempt,
files are retained even if its outcome is uncertain; this can leave an orphan
folder, but cannot delete images backing a potentially committed row. An error
after commit likewise retains the published result. Cancel near completion may
therefore still leave a complete result in history. The **Delete generation**
action confirms deletion, commits the metadata deletion (cascading Lens rows),
then removes the files. `DELETE /api/images/generations/{id}` is idempotent and
can retry interrupted file cleanup. No automatic age-based deletion is enabled.

Provider-disabled requests fail before streaming. Progress buffering is bounded
and coalesces stale progress; terminal results remain reliable. Requests exceeding
the two base64 input limits are rejected before Pydantic materializes them, and
image JSON is omitted from debug body logging. History uses a composite
`(created_at, id)` index, installed by migration `c2a8490df671`.

The 2026-11-28 audit validation includes regression tests for post-commit errors,
commit cancellation, ambiguous commit outcomes, provider preflight, progress
floods, oversized chunked bodies, EXIF masks, working crops, no-op edits, output
metadata, conversion cleanup, malformed events, reader cancellation and shared
Studio guards. Browser checks cover upload/white composite, paint/expand/undo,
legacy links, query removal, missing results and mobile navigation. Real 256px
and 512px guided replacements retained all outside pixels exactly; artifacts
are under `data/model-tests/inpainting-validation/results/studio-audit-256-20261128/`
and `studio-audit-512-final-20261128/`. Actual PostgreSQL publication, Lens cascade
and idempotent file deletion were checked with a temporary generation, which was
removed after the check.

## Model-based backend selection

The selected model determines its backend. `mflux:…` identifies the managed MLX
runtime, `diffusers:…` identifies the managed Diffusers runtime, and installed
Ollama image models use their Ollama name (an explicit `ollama:…` prefix is also
accepted). A reserved-prefix name imported into Ollama is advertised with the
`ollama:` prefix to keep ownership unambiguous. There is no automatic substitution
between backends, including when an explicit model is unavailable. Setup defaults
are used only when no model was selected.

Studio lists the profile's managed models, compatible installed Diffusers models,
and Ollama models advertising the `image` capability. Vision-only models are not
image generators. Every entry includes backend, installed state, runtime
availability and an explanation when unavailable. Saved drafts keep an offline
model selected with generation disabled; selecting another backend is explicit.
The image task preference and agent tool use the same routing. Backend enablement,
timeout and chat-memory release settings are independent in Brain → Tools.

An installed Ollama model does not establish image-API support. Ollama temporarily
removed experimental generation in 0.32.6; the adapter implements the documented
0.32.5 `/api/generate` image contract and blocks newer/unverified runtimes before
inference. It does not downgrade Ollama, convert weights or silently route them
through MLX. The legacy image API exposes text-to-image here; reference inputs,
masks and automatic upscaling are not advertised or silently discarded. New
Ollama editing APIs require an independently verified adapter update.

Ollama streams use the same application generation lock as managed workers,
bounded event decoding, request cancellation, output dimension/seed validation
and durable Studio publication. The selected backend and available Ollama model
digest are retained in saved parameters. Ollama models are discovered through
its configured API; installation remains separate from managed MLX/Diffusers
setup.


## Multiple reference images (Klein MLX)

In Studio choose **FLUX.2 Klein 4B · Reference images · MLX**, then **References**.
Add one to three PNG/JPEG/WebP files (10 MiB each), or choose saved generations.
The numbered cards define “image 1”, “image 2”, and “image 3” in your prompt.
Move/remove controls change those numbers; update the prompt accordingly. For example:
“Make the woman from image 1 sit in the chair from image 2, holding the drink from image 3.”
The references guide a new composition; identity, precise object details, text and
spatial relationships still depend on the model and are not guaranteed.

This is a separate MLX model selection. Selecting the installed Ollama Klein entry
still uses Ollama and retains its runtime availability restrictions. Z-Image remains
the Apple setup default and provides the existing img2img/inpainting workflow.
Klein references cannot be combined with that workflow's strength or painted mask.
Klein also supports ordinary text generation. Defaults are 768×768, four distilled
steps, and SPAN 4× enhancement; RealESRGAN remains optional.

Klein preparation reuses the pinned `x/flux2-klein:4b` Ollama checkpoint:
manifest SHA-256 `50a0c0ab15ac55078483105dc0aa5d0e3ba6a5103309f511adb85f3e3ab186e3`.
It verifies every blob, retains license/config/tokenizer files, and hard-links the
immutable tensors into `apple/klein-model/` on the same filesystem. No download,
full-precision conversion, or second 5.7 GB weight allocation is needed. Original
Ollama files are untouched; removing them does not remove the managed links.
A different checkpoint or filesystem is rejected explicitly. Preparation requires
the existing Apple MLX runtime; set up Apple image generation first if missing.

The offline worker maps the checkpoint's affine 4-bit/group-32 weights directly
into MFLUX 0.24.0, verifies all expected parameters/shapes, and frees its text
encoder before denoising. Each reference is oriented, flattened over white,
bounded to 512px on its longest side, and snapped to a 16px grid independently.
The output size does not crop every reference into the same aspect ratio.
The normalized references used for inference are saved in order alongside each
Studio result, making reload, rerun, and variation independent of the upload files.
Unfinished uploads are not stored in localStorage, and incomplete reference sets
are cleared together on reload to avoid silently changing image numbers.

Chat's `use_image_gen` also accepts `reference_images: [1, 2, 3]` with Klein MLX
selected for the image task. These indices refer to the current turn's attachments;
the list order defines numbering in the generation prompt. The prompt enhancer
is instructed to retain numbered references and their subject/object assignments.

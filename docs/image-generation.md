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
Old Apple SD-Turbo task preferences fall back to the current MLX profile default.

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

The oriented source image is retained as `source.png` alongside completed direct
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
applies migrations; restart the native app before using the new page. Failed or
cancelled generation does not publish a history entry. File staging is cleaned
up if database publication fails.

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

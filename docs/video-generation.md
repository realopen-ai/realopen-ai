# Studio Video v1

Studio → Video has a compact Generate/Extend/Edit workspace. Video Generation is optional; uploading and editing videos requires FFmpeg, independently of AI model support.

## Setup and generation

Enable **Video Generation** in **Settings → Modules**, then install its model. The installer creates an isolated, pinned MLX runtime on the native host. Existing experiment weights are reused only after their checkpoint hashes match the pinned model revision. Generation uses MLX on Apple Silicon and a separate pinned PyTorch/Diffusers runtime on NVIDIA Linux/WSL2 hosts. CPU and NVIDIA Small generation remain disabled. The model selector shows hardware eligibility and separate installation status for each option. Settings → Modules installs the profile default; Studio can install an optional selected model through the same installer.

Choose a starting PNG, JPEG or WebP, or use **Animate image** in the shared Studio library. Describe motion and enter a whole-number duration, or use the 2, 5, 10 and 15 second presets. LTX-Video 2B MLX supports up to 30 seconds through automatic continuation; other models currently support one or two seconds. The starting image is center-cropped to the landscape canvas. Seed is optional; the chosen seed is saved in the result recipe.

The locally validated LTX-Video 2B distilled 0.9.8 adapter uses streamed 8-bit T5/transformer weights, eight checkpoint sampling steps, and bounded VAE decoding. The 13B distilled MLX adapter uses its 48-layer architecture and causal temporal positions while preserving that streaming strategy. CUDA uses weight-only INT8 text/transformer quantization, tiled VAE decoding and sequential CPU offload below 24 GB VRAM (model offload on larger cards). It does not require native FP8 kernels. Text encoding completes and releases its model before the video transformer loads. The optional 13B dev path uses 30 steps with classifier-free guidance; it remains a single-stage render with Lanczos output, not the upstream multiscale refinement workflow. Each internal generation call is 768×480 at 24 fps with 25 or 49 frames; the extra initial frame is removed before export to deliver the requested duration. Every generated clip is immediately resized with Lanczos and exported as an H.264 MP4 at **1152×720**. There is no original-resolution download option. Lanczos increases output resolution without adding generated detail; AI upscaling and refinement remain deferred.

Generation shares the native hardware lock with image generation and speech synthesis. The 2B MLX baseline retains its 10 GiB MLX/11 GiB RSS ceilings. Larger models use budgets based on memory available when their worker starts, reserving at least 2 GiB or 12% of system memory; MLX allocations are capped at 65% of total memory. CUDA sets a per-process allocator budget with GPU headroom. All workers stop below 2 GiB available system memory or after 1 GiB additional swap-out. Distilled generation has a 15-minute limit and dev a 30-minute limit. These guards protect responsiveness and may stop a job when other models or applications consume memory. Worker messages identify the phase or memory condition. Details are logged locally under `data/logs/video-generation.log`.

## Editing

Upload a video up to 100 MiB and 30 minutes, or open an existing Studio video. The editor supports:

- A shared filmstrip timeline with start/end handles and frame preview at either boundary.
- A draggable crop region with free, 16:9, 9:16, 1:1 and 4:3 ratios; numeric percentages also support keyboard editing.
- Export speeds of 0.5×, 1×, 1.5× and 2×, with pitch-preserving original audio. The player's speed control affects playback only.
- Original, muted or replacement audio. Replacement tracks can come from an upload or saved Studio speech. Audio begins at the exported clip's start, is trimmed to fit, and is padded with silence if shorter.
- PNG/JPEG extraction at the preview position, and high/balanced MP4 export.

Exports create new assets and preserve the source. Video thumbnails, downloads and recipes remain in the shared library. Native video decoding capabilities vary by browser; a file that cannot play in the browser can still be edited if FFmpeg supports it.

## Jobs and storage

The backend persists job states and media assets separately. Closing a Studio tab does not cancel a submitted job. The shared queue reconnects to persisted states; cancellation waits for worker cleanup before releasing the runtime lock. Interrupted jobs are marked failed after a process restart instead of silently retrying expensive generation. Pending exports prevent deletion of their source video.

Assets live in `data/studio-video/`, job records in `data/studio-video-jobs/`, and the managed runtime in `data/video-generation/`. These generated data directories are not repository assets. Explicit deletion removes a saved video; successful jobs remove their working inputs and segments. Failed or cancelled generation jobs retain their inputs and completed segments for explicit **Resume**; they are not automatically retried. These checkpoints stay in the job directory until the job succeeds or local data is removed.

Text-to-video, manual clip merging, multitrack editing, AI enhancement and interpolation remain outside this workflow.

## Profile defaults and public evidence

| Profile | Default | Optional choices |
| --- | --- | --- |
| Apple Medium (16 GB) | 2B distilled Q8 | — |
| Apple Large (32 GB) | 2B distilled Q8 | 13B distilled Q8 |
| Apple XL (48–64+ GB) | 13B distilled Q8 | 2B distilled Q8 |
| NVIDIA Medium (8–12 GB VRAM) | 2B distilled INT8 | 13B distilled INT8 with offload |
| NVIDIA Large (16–24 GB VRAM) | 13B distilled INT8 | 2B distilled INT8 |
| NVIDIA XL (32+ GB VRAM) | 13B distilled INT8 | 13B dev INT8; 2B distilled INT8 |

Physical capacity is checked independently of the selected profile. The 13B distilled option requires at least 32 GB system memory; dev requires at least 48 GB system memory and a 32 GB-class GPU. These are conservative eligibility thresholds, not measured minimums for every device or guarantees that a job will fit beside other applications.

Only the baseline 2B Apple configuration has been exercised locally. Larger MLX and CUDA paths are identified as based on public evidence in Studio. Their compatibility, quality and speed on a particular device are not locally verified. The configuration choices are engineering recommendations informed by:

- [The official model catalogue](https://huggingface.co/Lightricks/LTX-Video#models--workflows): distilled for iteration speed, dev for higher quality.
- [The MLX port's benchmark](https://github.com/baisampayans/ltx-mlx#performance): 13B, eight steps, on an M3 Ultra with 256 GB memory. Its timings do not establish performance on 32–64 GB Macs or our streamed adapter.
- [A reproducible CUDA offload report](https://github.com/skyphusion-labs/vivijure-local-12gb/blob/main/docs/proof/BENCH-13B.md): 13B distilled, 768×512, 121 frames and ten steps, 108.4 seconds warm and 4.63 GB peak reserved GPU memory on a 20 GB RTX 4000 SFF Ada under a 12 GB allocator cap. This is not a measurement on an actual 8/12 GB card, nor our exact software/quantization configuration.
- [Diffusers LTX pipelines](https://huggingface.co/docs/diffusers/api/pipelines/ltx_video) and [weight-only quantization support](https://huggingface.co/docs/diffusers/quantization/quanto). Versions are pinned; no native FP8-kernel speedup is assumed.

Models share the text encoder/tokenizer files. Each checkpoint has its own readiness manifest, so installing an optional model neither marks other models ready nor invalidates already installed checkpoints. The exact selected model, precision and step count are retained in generated asset recipes.


### Generate from chat

Enable Video Generation and install the profile's model in Settings, then ask the
agent to animate an attached image. For a text-only request, the agent first uses
Image Generation to create a starting frame; that module must also be enabled and
ready. The video tool accepts only current-turn attachments or image IDs returned
by the image tool in that turn, never arbitrary file paths or remote URLs.

Chat uses the same queue, runtime limits and persistent video library as Studio.
Progress appears in chat; stopping the agent cancels its pending video job.
Completed clips include the custom player, a download action and an Open in Studio
link. The local chat model is unloaded before generation to leave memory for the
video runtime, then loads again when the assistant resumes. Video generation is
not offered in temporary chats because its library output is persistent.


### Models in Brain

Brain → Models lists the profile’s managed image and video models alongside
Ollama and Lens. It shows installed weights, runtime readiness, profile defaults
and per-model installation progress. These controls reuse the Studio/Settings
installers and existing caches. Module settings opens the existing module controls.
The managed inventory stays visible when the general model-manager host is offline;
unreachable video runtimes retain the profile catalogue with an availability message.


## Video continuation

Open a saved video and choose **Extend**, or select an eligible source from the
Extend tab. Describe the continued motion, enter the additional duration or choose a preset,
and optionally set a seed. The shared queue supports progress, cancellation and
restart recovery. The chat video tool also accepts a Studio `video_id` instead of
an image source to extend an existing clip.

Continuation currently uses the experiment-tested **LTX-Video 2B MLX** temporal
prefix path. Upload a local video directly in Extend, or choose an uploaded, edited or generated
clip from the library. Sources need at least seventeen frames and enough room for
the requested extension within the combined thirty-second limit. Trim longer
clips in Edit first. Existing continued outputs are eligible again.
Other models expose continuation as unavailable. Restart the native host after
updating so Studio receives the new capability flag; no additional weights are
needed when the 2B model is already installed.

The final 17 source frames are downscaled to the internal 768×480 canvas and jointly
encoded as motion context. The worker generates 41 or 65 frames at eight checkpoint
steps, then discards exactly the 17 conditioning frames. Only the 24 or 48 new frames
are upscaled to 720p. A working copy of uploaded or edited footage is normalized to landscape 1152×720
at 24 fps, fitting the image inside the canvas with padding rather than cropping.
Rotation is applied and duration is rounded to the nearest frame. Canonical
generated sources retain their encoded video frames. FFmpeg joins the normalized
source and new segments; original audio is retained through the source portion and
padded with silence during the generated extension. No new audio is generated. The combined clip is saved as a new asset with its parent ID, seed,
conditioning count and frame counts in the recipe; the source remains unchanged.
Pending continuation jobs prevent deletion of their source.

The same memory and time guards apply. Continuation has a larger sampling window
than base generation and may stop under memory pressure. Frame counts, seam timing
and source preservation are checked with real encoded media; worker dispatch is
tested without model inference. New inference and visual continuity still require
hardware testing. Movement, identity and detail can drift across segments; neither
interpolation nor AI refinement is applied to conceal seams.


### Longer clips and Resume

Generate treats duration as the final requested length. Extend treats it as added time;
for example, adding five seconds to a ten-second clip produces a fifteen-second clip.
The combined limit is thirty seconds. Each parent job performs as many one- or
two-second calls as needed, using the previous segment's final seventeen frames as
context. It publishes one final video, not a library entry for every segment.
The queue reports the current segment and overall progress.

A supplied seed starts the sequence; each subsequent segment increments it modulo
2³². The selected model, duration and individual segment seeds are saved in the
recipe. Resume verifies saved inputs and completed segments before continuing with
the same seeds, skipping finished work. It can recover after cancellation, worker
failure or a backend restart. Resume does not change the prompt or parameters;
start a new job to change them. A source snapshot allows an interrupted extension
to resume even if the original library asset is later deleted.

Restart the native host after updating to enable exact-duration export. Long jobs
retain the existing per-call memory guards and timeouts; requesting a longer clip
increases total work rather than increasing the inference window. Longer chains
can accumulate motion and identity drift. End-to-end visual quality still needs
hardware testing.

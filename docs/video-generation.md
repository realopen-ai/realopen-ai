# Studio Video v1

Studio → Video has a compact Generate/Edit workspace. Video Generation is optional; uploading and editing videos requires FFmpeg, independently of AI model support.

## Setup and generation

Enable **Video Generation** in **Settings → Modules**, then install its model. The installer creates an isolated, pinned MLX runtime on the native host. Existing experiment weights are reused only after their checkpoint hashes match the pinned model revision. Generation supports Apple Silicon profiles with at least 16 GB unified memory; CPU and NVIDIA generation are not enabled in this version.

Choose a starting PNG, JPEG or WebP, or use **Animate image** in the shared Studio library. Describe motion and choose approximately one or two seconds. The starting image is center-cropped to the landscape canvas. Seed is optional; the chosen seed is saved in the result recipe.

The validated LTX-Video 2B distilled 0.9.8 adapter uses streamed 8-bit T5/transformer weights, eight checkpoint sampling steps, and bounded VAE decoding. Internal generation is 768×480 at 24 fps with 25 or 49 frames. Every generated clip is immediately resized with Lanczos and exported as an H.264 MP4 at **1152×720**. There is no original-resolution download option. Lanczos increases output resolution without adding generated detail; AI upscaling and refinement remain deferred.

Generation shares the native hardware lock with image generation and speech synthesis. A separate worker process enforces limits of 10 GiB MLX memory, 11 GiB process RSS, at least 2 GiB available system memory, at most 1 GiB additional swap-out, and a 15-minute runtime. These guards protect responsiveness and may stop a job when other models or applications consume memory. Worker messages identify the phase or memory condition. Details are logged locally under `data/logs/video-generation.log`.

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

Assets live in `data/studio-video/`, job records in `data/studio-video-jobs/`, and the managed runtime in `data/video-generation/`. These generated data directories are not repository assets. Explicit deletion removes a saved video; inputs and transient results used by finished jobs are cleaned up.

Text-to-video, continuation/chaining, merging, multitrack editing, AI enhancement and interpolation are outside v1.

import { t } from "@/store/settingsStore";

/** Server messages people can act on, grouped by what they mean. */
const SERVER_MESSAGES = new Map(
  Object.entries({
    "Document not found": "errors.documentMissing",
    "Document file not found on disk": "errors.documentMissing",
    "File not found on disk": "errors.documentMissing",
    "Image not found.": "errors.imageMissing",
    "Image generation not found.": "errors.imageMissing",
    "Image file not found on disk": "errors.imageMissing",
    "Image file is unavailable.": "errors.imageMissing",
    "The source image is no longer available.": "errors.imageMissing",
    "The source generation is no longer available.": "errors.imageMissing",
    "The saved edit mask is no longer available.": "errors.maskMissing",
    "Conversation not found": "errors.chatMissing",
    "Chat not found.": "errors.chatMissing",
    "Project not found.": "errors.projectMissing",
    "Template not found": "errors.templateMissing",
    "A template with this name already exists.": "errors.templateName",
    "This template needs at least 3 slide layouts.": "errors.templateLayouts",
    "This template needs a slide layout with a title.": "errors.templateTitle",
    "This template needs a slide layout with a title and a text area.":
      "errors.templateText",
    "Only widescreen (16:9) templates are supported.": "errors.templateWide",
    "This template could not be used to make a slide.": "errors.templateSlide",
    "Memory not found": "errors.memoryMissing",
    "Skill not found": "errors.skillMissing",
    "Audio clip is unavailable.": "errors.audioMissing",
    "The original audio is unavailable.": "errors.audioMissing",
    "This video is unavailable.": "errors.videoMissing",
    "Transcript unavailable.": "errors.transcriptMissing",
    "This transcript is active or unavailable.": "errors.transcriptMissing",
    "Wait for the current response to finish": "errors.waitForResponse",
    "Finish the current turn before saving this chat": "errors.waitForResponse",
    "Workspace quota exceeded": "errors.workspaceFull",
    "Upload exceeds the 25 MB limit": "errors.sandboxFileTooLarge",
    "This does not look like a Groq API key":
      "settings.ai.providers.connectError",
    "Invalid API key — Groq rejected it (401)":
      "settings.ai.providers.connectError",
    "Timed out contacting Groq — check your connection": "errors.groqOffline",
    "Cannot reach Groq — check your connection": "errors.groqOffline",
    "Cannot connect to Ollama. Is it running?": "errors.ollamaOffline",
    "Model pull timed out": "errors.modelDownload",
    "Model installation failed. Check server logs.": "errors.modelDownload",
    "Image installation failed. Check the runtime and retry.":
      "errors.modelDownload",
    "Video model setup failed. Check the runtime log and retry.":
      "errors.modelDownload",
    "Not enough free space for the model cache and runtime import. Free disk space and retry.":
      "errors.modelDisk",
    "Not enough free disk space to upload these model files.":
      "errors.modelDisk",
    "Not enough disk space to continue the upload.": "errors.modelDisk",
    "Download requires access approval or authentication on Hugging Face.":
      "errors.modelPrivate",
    "This repository is gated or private. Public, ungated models are supported; check access and license on the source site.":
      "errors.modelPrivate",
    "The downloaded file is incomplete. Retry to resume it.":
      "errors.modelIncomplete",
    "Model checksum verification failed. Retry to download a fresh copy.":
      "errors.modelIncomplete",
    "Invalid resume response. Retry the model download.":
      "errors.modelIncomplete",
    "The downloaded file exceeds its catalog size.": "errors.modelIncomplete",
    "Cannot reach the model catalog or read its metadata. Check connectivity and try again.":
      "errors.modelCatalog",
    "The catalog is rate limited. Please try again later.":
      "errors.modelCatalog",
    "Model or variant not found in this catalog.": "errors.modelMissing",
    "That model tag is not listed in Ollama Hub.": "errors.modelMissing",
    "The selected variant is no longer available. Inspect the model again.":
      "errors.modelMissing",
    "This model already has an active installation job.": "errors.modelBusy",
    "That model name is already installed. Choose another name or remove it first.":
      "errors.modelName",
    "The selected runtime is offline. Start it before installing a model.":
      "errors.modelOffline",
    "Ollama rejected the operation. Check your runtime version and model compatibility.":
      "errors.modelRejected",
    "Ollama could not install this model. Check runtime logs for architecture, storage, or version requirements.":
      "errors.modelRejected",
    "A model configuration file is invalid or too large.":
      "errors.importDamaged",
    "The Safetensors shard index is invalid.": "errors.importDamaged",
    "A selected GGUF file has an invalid header or unsupported version.":
      "errors.importDamaged",
    "A selected Safetensors file has an invalid header.":
      "errors.importDamaged",
    "A selected Safetensors file has invalid metadata.": "errors.importDamaged",
    "The model has invalid quantization metadata.": "errors.importDamaged",
    "No complete model variant found. Include all model shards and companion files.":
      "errors.importIncomplete",
    "The Safetensors index references a missing or unsafe shard.":
      "errors.importIncomplete",
    "The model upload is incomplete. Include every selected file.":
      "errors.importIncomplete",
    "This model bundle is missing config.json.": "errors.importIncomplete",
    "A selected model file is missing or is not a regular file.":
      "errors.importIncomplete",
    "No supported model files found. Choose a GGUF file or a model folder.":
      "errors.importNoModel",
    "Choose a GGUF file, or the folder containing Safetensors/MLX weights and tokenizer files.":
      "errors.importNoModel",
    "Select at least one nonempty model weight file.": "errors.importNoModel",
    "No model files were selected for import.": "errors.importNoModel",
    "That host path does not exist or cannot be read.": "errors.importPath",
    "Cannot read that model path. Check its location and permissions on the host.":
      "errors.importPath",
    "Cannot read the local model files. Check their location and permissions on the host.":
      "errors.importPath",
    "Choose an absolute host file/folder path, not a symbolic link.":
      "errors.importPath",
    "Local import not found. Select the files or host path again.":
      "errors.importAgain",
    "The local model files changed. Inspect the source again before importing.":
      "errors.importAgain",
    "The selected local model variant is no longer available.":
      "errors.importAgain",
    "This upload is already closed.": "errors.importAgain",
    "Upload position changed. Retry the file selection.": "errors.importAgain",
    "This model exceeds the configured local import size limit.":
      "errors.importTooLarge",
    "Too many model files. Choose a single model folder.":
      "errors.importTooMany",
    "Local Ollama import failed. Check the host runtime log and model architecture compatibility.":
      "errors.importRejected",
    "Local MLX import is unavailable in this runtime.": "errors.importRejected",
    "Only Ollama and Hugging Face model links are supported.":
      "errors.modelLink",
    "Use a model name such as qwen3:8b or my-model:q4.": "errors.modelLink",
    "Use a Hugging Face repository such as publisher/model.":
      "errors.modelLink",
    "Paste a public HTTPS Ollama or Hugging Face model link without query parameters.":
      "errors.modelLink",
    "Use a repository link or a link to a model file.": "errors.modelLink",
    "Invalid model link.": "errors.modelLink",
    "Model manager unavailable. Start or restart the host runtime.":
      "errors.modelService",
    "Model runtime unavailable. Check host runtime logs.":
      "errors.modelService",
    "Deck not found": "errors.itemMissing",
    "Card not found": "errors.itemMissing",
    "Quiz not found": "errors.itemMissing",
    "Note not found": "errors.itemMissing",
    "Notebook not found": "errors.itemMissing",
    "Sandbox not found": "errors.itemMissing",
    "Automation not found.": "errors.itemMissing",
    "Artifact not found": "errors.itemMissing",
    "Attempt not found": "errors.itemMissing",
    "Source document not found": "errors.itemMissing",
    "Notebook item not found": "errors.itemMissing",
    "Uploaded file not found": "errors.itemMissing",
    "This job is unavailable.": "errors.itemMissing",
    "Quiz changed; reload before editing": "errors.changedElsewhere",
    "Artifact changed; read the latest version before editing":
      "errors.changedElsewhere",
    "Artifact changed; retry against the latest version":
      "errors.changedElsewhere",
    "Card was reviewed elsewhere. Reload the study session.":
      "errors.changedElsewhere",
    "The selected conversation branch has changed": "errors.changedElsewhere",
    "The local model is unavailable. Nothing was changed.":
      "errors.modelUnavailable",
    "Card editing is unavailable. Nothing was changed.":
      "errors.modelUnavailable",
    "Local quiz generation unavailable. Nothing was saved.":
      "errors.modelUnavailable",
    "The local chat model could not enhance this prompt. Please try again.":
      "errors.modelUnavailable",
    "The model returned an invalid proposal. Nothing was changed.":
      "errors.modelInvalid",
    "The model returned an invalid quiz. Nothing was saved.":
      "errors.modelInvalid",
    "The model returned an invalid card proposal. Nothing was changed.":
      "errors.modelInvalid",
    "Configure a local chat model to generate quizzes":
      "errors.chooseChatModel",
    "Write some note content first": "errors.noteEmpty",
    "A deck can contain at most 100 cards": "errors.deckFull",
    "Attempt already submitted": "errors.quizSubmitted",
    "A message cannot be empty": "errors.messageEmpty",
    "The message has not changed": "errors.messageSame",
    "Too many temporary chats": "errors.tooManyTemporary",
    "Too many temporary chat attachments": "errors.temporaryFull",
    "Temporary chat attachments exceed 64 MiB": "errors.temporaryFull",
    "Temporary chat staging is no longer available": "errors.temporaryExpired",
    "Wait for the active run to finish before deleting this automation.":
      "errors.waitForRun",
    "Host sandbox runtime failed. Check server logs.": "errors.workspaceFailed",
    "Sandbox deletion failed. Check server logs.": "errors.workspaceFailed",
    "Media inspection is unavailable. Run runtime setup to install FFmpeg, then retry.":
      "errors.ffmpegMissing",
    "Audio enhancement could not finish. Check the FFmpeg installation and retry.":
      "errors.ffmpegMissing",
    "Thumbnail unavailable — LibreOffice is not installed.":
      "errors.libreOfficeMissing",
    "PDF view unavailable — LibreOffice is not installed.":
      "errors.libreOfficeMissing",
    "PDF export requires LibreOffice": "errors.libreOfficeMissing",
    "Speech unavailable": "errors.voiceFailed",
    "Could not prepare voice. Check server logs.": "errors.voiceFailed",
    "Could not import voice. Check server logs.": "errors.voiceFailed",
    "This voice could not be prepared. Check your connection and Hugging Face access, then retry.":
      "errors.voiceFailed",
    "The custom voice could not be updated. Please retry.":
      "errors.voiceFailed",
    "The converted file has expired. Convert the source again.":
      "errors.resultExpired",
    "A result is unavailable or expired. Upload and convert it again before downloading the ZIP.":
      "errors.resultExpired",
    "An image is unavailable or expired. Upload it again before combining.":
      "errors.resultExpired",
    "This image could not be read. Choose a valid image file.":
      "errors.imageUnreadable",
    "The image could not be read for text extraction.":
      "errors.imageUnreadable",
    "Paste a Hugging Face access token starting with hf_.":
      "errors.tokenInvalid",
    "This token is invalid or expired. Create a new read token and try again.":
      "errors.tokenInvalid",
    "Hugging Face is temporarily unavailable. Please try again shortly.":
      "errors.huggingFaceOffline",
    "Could not reach Hugging Face. Check your connection and try again.":
      "errors.huggingFaceOffline",
    "Failed to apply setup. Check server logs.": "errors.settingsFailed",
    "Could not save search provider preferences": "errors.settingsFailed",
    "Could not store the credential": "errors.settingsFailed",
    "Could not save the configuration": "errors.settingsFailed",
    "Voice is disabled": "errors.voiceOff",
    "Enable Voice before preparing a voice.": "errors.voiceOff",
    "Enable Image Generation to create images.": "errors.imagesOff",
    "Upload a supported image under 20 MiB.": "errors.imageTooLarge",
    "Choose an image under 20 MiB.": "errors.imageTooLarge",
    "Upload a supported image under 20 megapixels.": "errors.imageTooDetailed",
    "Choose a file under 100 MiB.": "errors.fileTooLarge",
    "This file is empty.": "errors.fileEmpty",
    "This file is protected by a password. Remove the password, then add it again.":
      "errors.fileLocked",
    "This is an old Office format. Save it as docx, xlsx or pptx, or install LibreOffice in Settings, then add it again.":
      "errors.fileOldFormat",
    "This file is damaged or has the wrong type. Save a new copy, then add it again.":
      "errors.fileDamaged",
    "Document processing failed. Check server logs.": "errors.documentFailed",
    "Processing was interrupted. Re-index this document to finish.":
      "errors.documentInterrupted",
    "This upload has expired. Choose the file again.": "errors.uploadExpired",
    "Voice sample must be a .wav file": "errors.voiceSampleType",
    "Voice sample is larger than 20 MB": "errors.voiceSampleSize",
    "Enter a voice name.": "errors.voiceName",
    "Choose an available voice.": "errors.chooseVoice",
    "Choose at least one enhancement.": "errors.chooseEnhancement",
    "Describe the image you want to create.": "errors.describeImage",
    "Choose one source image.": "errors.chooseSourceImage",
    "Choose a source image before painting an edit mask.":
      "errors.chooseSourceImage",
    "Choose an image model supported by this hardware profile.":
      "errors.chooseImageModel",
    "Generate and save subtitle cues before exporting.":
      "errors.subtitlesFirst",
    "Wait for transcription to finish before exporting.":
      "errors.waitForTranscription",
    "Wait for conversion to stop before removing the file.":
      "errors.waitForConversion",
    "Wait for these images to finish converting.": "errors.waitForConversion",
    "Wait for this video's export to finish before deleting it.":
      "errors.waitForExport",
    "Submit the quiz before creating flashcards": "errors.submitQuizFirst",
    "Submit the quiz before retrying missed questions":
      "errors.submitQuizFirst",
    "No missed questions to retry": "errors.noMissedQuestions",
    "Index this document in Workspace before adding it.":
      "errors.indexDocumentFirst",
    "PDF conversion failed.": "errors.pdfFailed",
    "Image enhancement failed. Please try again.": "errors.enhanceFailed",
    "Response generation failed. Check server logs.": "errors.responseFailed",
    "This temporary chat is busy.": "errors.waitForResponse",
    "This automation timed out.": "automations.errors.timed_out",
    "This automation could not complete.":
      "automations.errors.generation_failed",
    "This check could not verify its findings. See the tool activity for details.":
      "automations.errors.verification_failed",
    "The trim range is outside this file or exceeds the 30-second GIF limit. Adjust the start/end times and retry.":
      "errors.trimRange",
    "This would export too many images. Choose a longer interval, a shorter segment, or smaller dimensions.":
      "errors.tooManyFrames",
    "This file cannot be made that small. Choose a larger target size, smaller dimensions, or a shorter segment.":
      "errors.targetSize",
    "Conversion could not finish. Try another format, a smaller size, or upload the file again.":
      "errors.conversionFailed",
    "Model preparation failed. Please try again.": "errors.modelPreparation",
    "Image generation failed. Please try again.": "errors.imageFailed",
    "Video runtime failed. Please retry.": "errors.videoFailed",
    "Subtitle alignment setup failed. Check the native runtime log and retry.":
      "errors.alignmentFailed",
    "Subtitle alignment failed. Check the native runtime log.":
      "errors.alignmentFailed",
    "The download timed out. Retry to resume the saved download.":
      "errors.downloadStopped",
    "The connection was interrupted. Retry to resume the saved download.":
      "errors.downloadStopped",
    "There was a problem saving the model. Check free disk space and retry.":
      "errors.modelSave",
    "Choose one audio file or saved clip.": "errors.audioRequirements",
    "Choose a readable audio file under 100 MiB and 30 minutes, or an available saved clip.":
      "errors.audioRequirements",
    "Choose an available clip with audio, enable speech recognition, and install the selected subtitle timing model with a supported language.":
      "errors.transcribeRequirements",
    "Choose audio or video with sound under 100 MiB and 30 minutes. Enable speech recognition and prepare the selected subtitle timing method.":
      "errors.transcribeRequirements",
    "This file could not be read. Use a supported media file under 100 MiB, up to 30 minutes and 8192 pixels per side, or an unprotected PDF of up to 200 pages.":
      "errors.mediaUnreadable",
    "The selected results exceed 512 MiB. Download them individually.":
      "errors.resultsTooLarge",
    "These images could not be combined into a PDF. Remove any damaged file and retry.":
      "errors.imagesToPdf",
    "Choose a supported video under 100 MiB, up to 30 minutes and 8192 pixels per side.":
      "errors.videoRequirements",
    "Choose valid UTF-8 or UTF-16 SRT/VTT subtitles under 1 MiB, with ordered cues within 30 minutes.":
      "errors.subtitleFile",
    "Choose a valid starting image and leave room in the video queue.":
      "errors.videoStart",
    "Choose an available video with at least 17 frames and leave room in the queue. Extended videos must fit within 30 seconds.":
      "errors.videoExtend",
    "Choose an available video and leave room in the queue.":
      "errors.videoQueue",
    "This job cannot be resumed. Check its saved inputs and available queue space.":
      "errors.videoResume",
    "Choose a frame inside an available video.": "errors.videoFrame",
    "The generation was removed from history, but its files could not be deleted. Retry deleting this generation.":
      "errors.imageFiles",
    "This Ollama backend supports text-to-image only. Choose an editing-capable model for source images or masks.":
      "errors.imageTextOnly",
    "Choose the supported Klein MLX model.": "errors.imageKlein",
    "Choose Klein MLX to combine numbered reference images.":
      "errors.imageKlein",
    "Use Klein's numbered references for image editing.": "errors.imageKlein",
    "Use numbered references or a source with an edit mask, not both.":
      "errors.imageReferenceOrMask",
    "Choose one image for each numbered reference.": "errors.imageReferences",
    "A reference image is no longer available.": "errors.imageMissing",
    "A saved reference is no longer available.": "errors.imageMissing",
    "The original image attachment is no longer available":
      "errors.imageMissing",
    "Enable local image generation in Brain → Tools → Image Generation.":
      "errors.imagesOff",
    "Use the original image, up to 2048 pixels per side and 4 megapixels.":
      "errors.imageSize",
    "SigLIP2 could not read the image. Check the model installation.":
      "errors.imageSearch",
    "Text extraction is unavailable. Check Tesseract in Settings → Dependencies.":
      "errors.textExtraction",
    "Memory text cannot be empty": "errors.memoryEmpty",
    "Model upload disconnected. Check the host runtime and retry.":
      "errors.modelService",
    "Wait for the notebook response to finish before changing its sources":
      "errors.waitForResponse",
    "Choose a shared document from Workspace.": "errors.sharedDocument",
    "Select a section of at most 12000 characters": "errors.selectionSize",
    "Select a nonempty section of at most 12000 characters":
      "errors.selectionSize",
    "Selection no longer belongs to the saved note": "errors.selectionChanged",
    "Duplicate card question": "errors.cardExists",
    "Delete the notebook instead of its conversation": "errors.deleteNotebook",
    "Dictation exceeds 5 minutes": "errors.dictationLength",
    "Voice details are unavailable. Check that the native runtime is running, then retry.":
      "errors.voiceFailed",
    "Invalid custom voice.": "errors.customVoice",
    "Custom voices require the native voice runtime.": "errors.customVoice",
    "Custom voice not found, or the native runtime needs a restart after updating.":
      "errors.customVoice",
    "Conversation search failed. Check server logs.": "errors.searchFailed",
    "Page rendering failed. Please try again or download the file.":
      "errors.previewFailed",
    "Artifact version not found": "errors.itemMissing",
    "Artifact output not found": "errors.itemMissing",
  }),
);

/** Server messages that contain a name, a number or a file type. */
const SERVER_PATTERNS: [RegExp, string][] = [
  [/^The download server returned HTTP \d+\./, "errors.modelDownload"],
  [/^Installation could not finish \(/, "errors.modelDownload"],
  [/^Unsupported file type: /, "errors.fileType"],
  [/^Digestion failed: /, "errors.documentFailed"],
  [/^No preview available for /, "errors.previewFailed"],
  [/^Document preview unavailable — LibreOffice /, "errors.libreOfficeMissing"],
  [/^PDF preview unavailable — /, "errors.previewFailed"],
  [/^Audio export could not finish\./, "errors.ffmpegMissing"],
  [/^Choose a non-empty file under /, "errors.fileTooLarge"],
  [/^A batch can contain up to 12 files\./, "errors.batchFull"],
  [/^Host runtime unavailable or outdated\./, "errors.searchService"],
  [/^Saved provider preferences are unavailable\./, "errors.searchSettings"],
  [
    /^The (generation|video) runtime could not be reached\./,
    "errors.modelService",
  ],
  [/ is not installed or not on PATH\./, "errors.installerMissing"],
  [/ removal failed \(exit code -?\d+\)\./, "errors.removeAdmin"],
  [
    / failed \(exit code -?\d+\)\. If administrator access/,
    "errors.installAdmin",
  ],
  [/ finished, but .* is not detectable\./, "errors.installNotFound"],
  [/ was not installed by this native runtime\./, "errors.removeElsewhere"],
  [/ to free memory and retry\.$/, "job.lowMemory"],
  [/^Could not free the chat model's (GPU )?memory/, "job.lowMemory"],
  [/^Free more GPU memory/, "job.lowMemory"],
  [
    /^(Image (generation|processing)|Klein|Ollama image generation) timed out\./,
    "errors.imageTimeout",
  ],
  [
    /^(Install (or repair )?(the|this) (selected )?image model|Set up the Apple Silicon image runtime|Prepare the local Klein model)/,
    "errors.imageModelMissing",
  ],
  [/^The object boundary model /, "errors.imageModelMissing"],
  [/^The selected area was unchanged\./, "errors.imageUnchanged"],
  [/^The image runtime /, "errors.imageRestart"],
  [
    /^(Klein (exited|preparation)|The image worker returned no image)/,
    "errors.imageFailed",
  ],
  [/^Paint an edit area first\./, "errors.imageArea"],
  [/^This resolution exceeds /, "errors.imageResolution"],
  [/^Cannot reach Ollama\./, "errors.ollamaOffline"],
  [
    /^(Ollama \S+ is not supported for image generation|This Ollama build's image API|Select a local Ollama image model|Ollama could not generate this image)/,
    "errors.ollamaImages",
  ],
  [/^Ollama('s)? (image|returned|finished) /, "errors.imageFailed"],
  [
    /^(Long videos require|Install the LTX-Video 2B MLX)/,
    "errors.videoLongModel",
  ],
  [/^Enable Video Generation /, "errors.videoOff"],
  [/^Lens is busy indexing\./, "errors.imageSearchBusy"],
  [/^Lens model files are offloaded /, "errors.modelInCloud"],
  [/^(Lens encod|Install the profile's SigLIP2)/, "errors.imageSearch"],
  [
    /^(This export format is unavailable\.|FFmpeg is unavailable\.)/,
    "errors.ffmpegMissing",
  ],
  [/^Cancel the active installation before /, "errors.cancelInstallFirst"],
  [/^The target model name is now installed\./, "errors.modelName"],
  [/^No installable tags found\./, "errors.modelCatalog"],
  [
    /^(Too many redirects|The model download redirected|Ollama ended the installation)/,
    "errors.modelDownload",
  ],
  [/^Skill '.*' already exists$/, "errors.skillExists"],
];

const OFFLINE =
  /^(failed to fetch|load failed|fetch failed|networkerror\b.*|network error|cannot reach the server)\.?$/i;
const STATUS_NAMES = new Map(
  Object.entries({
    "not found": 404,
    "internal server error": 500,
    "bad gateway": 502,
    "service unavailable": 503,
    "gateway timeout": 504,
  }),
);
const STATUS =
  /^(?:HTTP|(?:[A-Za-z]+ )*request failed:?|error)\s*\(?(\d{3})\)?\.?$/i;
const UNREADABLE =
  /^(?:Invalid [a-z ]+ (?:response|inventory|options|progress|stream|settings)\.|Unexpected (?:token|end of JSON)\b.*|JSON\.parse:.*)$/;

/** What went wrong, in the language of the interface. */
export function errorText(error: unknown, fallback = ""): string {
  const message = (
    error instanceof Error
      ? error.message
      : typeof error === "string"
        ? error
        : ""
  ).trim();
  if (OFFLINE.test(message)) return t("errors.offline");
  const status =
    STATUS_NAMES.get(message.toLowerCase()) ??
    Number(STATUS.exec(message)?.[1] ?? 0);
  if ([502, 503, 504].includes(status)) return t("errors.offline");
  if (status === 404) return fallback || t("errors.notFound");
  if (!message || status || UNREADABLE.test(message))
    return fallback || t("errors.unexpected");
  const key =
    SERVER_MESSAGES.get(message) ??
    SERVER_PATTERNS.find(([pattern]) => pattern.test(message))?.[1];
  return key ? t(key) : message;
}

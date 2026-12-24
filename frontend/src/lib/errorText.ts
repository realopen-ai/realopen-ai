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
  }),
);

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
  const key = SERVER_MESSAGES.get(message);
  return key ? t(key) : message;
}

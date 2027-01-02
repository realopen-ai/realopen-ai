import { t } from "@/store/settingsStore";

/** Server messages people can act on, grouped by what they mean. */
const SERVER_MESSAGES = new Map(
  Object.entries({
    "Enter the full address of the service, such as https://example.com/mcp.":
      "connections.error.address",
    "Use an https:// address. An http:// address only works on your own computer or network.":
      "connections.error.plainHttp",
    "This key contains characters that cannot be sent. Copy it again.":
      "connections.error.keyText",
    "This header name cannot be used.": "connections.error.header",
    "This service needs a key.": "connections.error.needsKey",
    "The access to this service has ended. Sign in again under Brain → Connections.":
      "connections.error.signInAgain",
    "Your sign-in does not allow this at the service.":
      "connections.error.notAllowed",
    "Signing in only works in a browser on the computer that runs the app. Open the app there.":
      "connections.error.ownComputer",
    "This app cannot sign in to this service. Use a key instead.":
      "connections.error.noSignIn",
    "The sign-in page of the service did not answer. Try again later.":
      "connections.error.signInPage",
    "The service did not give access. Sign in again if this was a mistake.":
      "connections.error.declined",
    "The sign-in did not work. Start it again.":
      "connections.error.signInFailed",
    "This sign-in is no longer open. Start it again.":
      "connections.error.signInExpired",
    "The service refused this key.": "connections.error.refused",
    "The service did not answer. Check the address and your connection.":
      "connections.error.unreachable",
    "The service has a problem right now. Try again later.":
      "connections.error.broken",
    "No MCP service was found at this address. Check it in the instructions of the service.":
      "connections.error.notMcp",
    "The service sent more data than the app accepts.":
      "connections.error.tooLarge",
    "These tools have changed. Look at them again.":
      "connections.error.toolsChanged",
    "Connection not found.": "errors.itemMissing",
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
    "The network access could not be changed.": "settings.network.failed",
    "Network access can only be changed in the Docker version.":
      "settings.network.failed",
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
    "Host sandbox runtime unavailable. Check server logs.":
      "errors.workspaceFailed",
    "The workspace needs Docker. Start Docker, then try again.":
      "errors.workspaceDocker",
    "The workspace could not do this. Check that it is running, then try again.":
      "errors.workspaceAction",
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
    "The embedding model is not available. Start Ollama, then try again.":
      "errors.embeddingOff",
    "No text was found in this file, so there is nothing to search. Check that its pages are not blank.":
      "errors.fileNoText",
    "This file is protected by a password. Remove the password, then add it again.":
      "errors.fileLocked",
    "This is an old Office format. Save it as docx, xlsx or pptx, or install LibreOffice in Settings, then add it again.":
      "errors.fileOldFormat",
    "This type of file needs LibreOffice. Install it in Settings, or save the file as docx, xlsx or pptx, then add it again.":
      "errors.fileNeedsLibreOffice",
    "This file is damaged or has the wrong type. Save a new copy, then add it again.":
      "errors.fileDamaged",
    "This file unpacks to an unusually large size, so it was not opened. Save a new copy, then add it again.":
      "errors.fileUnpacksTooLarge",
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
    "The automation chat is no longer available.": "errors.chatMissing",
    "The automation project is unavailable.": "errors.projectMissing",
    "Wait for the current response to finish before resuming.":
      "errors.waitForResponse",
    "A response is already running in this conversation.":
      "errors.waitForResponse",
    "The selected branch already has a response": "errors.changedElsewhere",
    "A staged memory changed outside this chat": "errors.changedElsewhere",
    "Cannot connect to the AI engine. Is it running?": "errors.engineOffline",
    "The model returned an empty reply twice. Any completed results have been kept. Try again or shorten the request.":
      "errors.emptyReply",
    "Agent round limit reached; the request may be incomplete.":
      "errors.roundLimit",
    "The model repeatedly returned invalid tool arguments; these calls were not executed.":
      "errors.toolUse",
    "The model repeatedly returned invalid tool-call JSON. Nothing was executed for these calls.":
      "errors.toolUse",
    "The model could not rebuild valid tool arguments within the retry limit.":
      "errors.toolUse",
    "This request came from another website.": "errors.anotherSite",
    "The app does not know this address. Add its name to ALLOWED_HOSTS in .env.":
      "errors.unknownAddress",
    "Document Search is disabled. Enable it in Brain → Tools to use /library.":
      "errors.commandOff",
    "Document Search is disabled. Enable it in Brain → Tools to use /find.":
      "errors.commandOff",
    "Web Search is disabled. Enable it in Brain → Tools to use /web.":
      "errors.commandOff",
    "Coder is unavailable. Check Brain → Tools to use /coder.":
      "errors.commandOff",
    "Enable a source reading tool in Brain → Tools to use the selected files.":
      "errors.commandOff",
    "Summarize Artifact is unavailable. Check Brain → Tools.":
      "errors.commandOff",
    "Library search is unavailable in notebooks. Use the notebook's selected sources.":
      "errors.commandNotebook",
    "Web Search is unavailable in notebooks. Use the notebook's selected sources.":
      "errors.commandNotebook",
    "Enter a search query after /library.": "errors.commandText",
    "Enter a search query after /web.": "errors.commandText",
    "Enter a task after /coder.": "errors.commandText",
    "Enter a topic or instructions after /quiz.": "errors.commandText",
    "Choose a single artifact from its preview to use this version in chat.":
      "errors.commandFile",
    "Select one file for /summarize.": "errors.commandFile",
    "Specify which file to summarize after /summarize.": "errors.commandFile",
    "Attach a document or specify an artifact after /summarize.":
      "errors.commandAttach",
    "Enter between 1 and 300 characters of exact text after /find.":
      "errors.findText",
    "Summary instructions must be 1,000 characters or fewer.":
      "errors.summaryText",
    "Save this chat before using /coder.": "errors.coderChat",
    "Use /coder in a regular saved chat. Coder is unavailable in notebooks.":
      "errors.coderChat",
    "A selected source is no longer available in this chat. Select the sources again.":
      "errors.sourceGone",
    "Only stopped, failed or interrupted coding tasks can be resumed.":
      "errors.taskResume",
    "This task predates resumable checkpoints. Start a new coding request.":
      "errors.taskOld",
    "Resume the latest coding task in this workspace instead.":
      "errors.taskLatest",
    "Coding task is no longer running": "errors.taskStopped",
    "Coding task not found": "errors.itemMissing",
    "Coding task not found in this conversation.": "errors.itemMissing",
    "Model installation job not found.": "errors.itemMissing",
    "Sandbox operation failed. Check server logs.": "errors.workspaceFailed",
    "Document processing failed.": "errors.documentFailed",
    "Unknown error: digestion completed without result or error":
      "errors.documentFailed",
    "Unknown error: reindex completed without result or error":
      "errors.documentFailed",
    "No chunks produced from document": "errors.documentFailed",
    "Dependency installation failed. Check server logs.":
      "errors.installFailed",
    "Could not detect OS distribution.": "errors.installUnsupported",
    "Cannot prepare dependency installation for this platform. Check server logs for details.":
      "errors.installUnsupported",
    "Dependency removal failed. Check server logs.": "errors.removeFailed",
    "Cannot prepare dependency removal for this platform. Check server logs for details.":
      "errors.removeFailed",
    "Wait for this transcript to finish before saving changes.":
      "errors.waitForTranscript",
    "The key was rejected — check it and try again": "errors.keyRejected",
    "Save the Google CSE id before (or together with) the API key":
      "errors.searchEngineId",
    "Groq model selected but no API key is saved": "errors.engineKey",
    "Renderer did not produce a file": "errors.exportFailed",
    "The model manager is shutting down. Try again shortly.":
      "errors.modelService",
    "Finish uploading the model files before inspecting or importing them.":
      "errors.importAgain",
    "Choose a skill ZIP or folder": "errors.skillFile",
    "Skill archive must contain exactly one SKILL.md": "errors.skillFile",
    "Select one skill folder containing SKILL.md": "errors.skillFile",
    "SKILL.md must start with YAML frontmatter": "errors.skillHeader",
    "SKILL.md frontmatter is not closed": "errors.skillHeader",
    "Skill frontmatter must be a mapping": "errors.skillHeader",
    "Skill name must contain letters or numbers": "errors.skillRequired",
    "Skill name and description are required": "errors.skillRequired",
    "Skill archive exceeds 10 MB": "errors.skillSize",
    "Extracted skill exceeds 10 MB": "errors.skillSize",
    "Skill folder exceeds 10 MB": "errors.skillSize",
    "Skill instructions exceed 200 KB": "errors.skillSize",
    "Skill archive contains too many files": "errors.skillSize",
    "Skill archive cannot contain symbolic links": "errors.skillUnsafe",
    "Skill archive contains an unsafe path": "errors.skillUnsafe",
    "Skill folder contains an unsafe path": "errors.skillUnsafe",
    "Image request exceeds the supported size.": "errors.imageTooLarge",
    "Upload a supported image under 20 MiB and 20 megapixels.":
      "errors.imageTooLarge",
    "Upload an image under 20 MiB.": "errors.imageTooLarge",
    "The normalized image exceeds 20 MiB.": "errors.imageTooLarge",
    "Image file is unavailable or invalid.": "errors.imageMissing",
    "Choose a still image under 20 MiB and 16 megapixels.": "errors.imageStill",
    "The mask must match the source image dimensions or working canvas.":
      "errors.imageMask",
    "Choose a valid still image and matching mask.": "errors.imageMask",
    "Choose a valid black-and-white mask matching the source image.":
      "errors.imageMask",
    "Paint the area you want to change before generating.": "errors.imageArea",
    "Increase strength or steps so img2img performs at least one denoising step.":
      "errors.imageStrength",
    "Increase change strength or steps to perform at least one editing step.":
      "errors.imageStrength",
    "Describe the image in 1–4000 characters.": "errors.imageDescription",
    "Please shorten the image description to about 300 words.":
      "errors.imageDescription",
    "The image model declined this request. Please try a different description.":
      "errors.imageDeclined",
    "The generated image exceeds the supported size. Try a smaller resolution.":
      "errors.imageSmaller",
    "The enhanced image exceeds the supported size.": "errors.imageSmaller",
    "The upscaled image exceeds 20 MiB.": "errors.imageSmaller",
    "The image worker is busy. Wait for the current task to finish and retry.":
      "errors.imageBusy",
    "Cannot reach the image worker. Restart the native runtime and retry.":
      "errors.imageRestart",
    "Upscale the original image, up to 2048 pixels per side and 4 megapixels.":
      "errors.imageSize",
    "Upscaling supports originals up to 2048 pixels per side and 4 megapixels.":
      "errors.imageSize",
    "The upscaler returned no image. Please retry.": "errors.enhanceFailed",
    "CUDA is unavailable. Install a compatible NVIDIA driver and rerun image generation setup.":
      "errors.imageGpu",
    "Metal acceleration is unavailable. Image generation requires native Apple Silicon execution.":
      "errors.imageGpu",
    "Model download did not return its files. Please retry installation.":
      "errors.modelIncomplete",
    "The model download is incomplete. Retry installation.":
      "errors.modelIncomplete",
    "Image model checksum mismatch. Retry installation.":
      "errors.modelIncomplete",
    "Upscaler checksum mismatch. Retry installation.": "errors.modelIncomplete",
    "Image editing model download failed its integrity check. Retry setup.":
      "errors.modelIncomplete",
    "Object boundary model failed its integrity check. Retry setup.":
      "errors.modelIncomplete",
    "The image model is not ready. Rerun installation in Settings → Modules → Image Generation.":
      "errors.imageModelMissing",
    "The image generation runtime is incomplete. Rerun image generation setup.":
      "errors.imageModelMissing",
    "The image editing model is missing or incomplete. Repair Image Generation setup.":
      "errors.imageModelMissing",
    "Repair image generation setup to install the supported editing runtime.":
      "errors.imageModelMissing",
    "Upscaler weights are incomplete. Repair image generation setup.":
      "errors.imageModelMissing",
    "The installed Klein weights are incomplete or damaged. Repair Klein in Ollama first.":
      "errors.imageModelMissing",
    "Image model produced invalid values.": "errors.imageFailed",
    "Image editing produced invalid values. Retry with a different seed.":
      "errors.imageFailed",
    "Klein produced invalid values. Try a different seed.":
      "errors.imageFailed",
    "Choose one to three reference images, in the order used in your prompt.":
      "errors.imageReferenceSize",
    "Reference images must be at least 16 pixels on each side.":
      "errors.imageReferenceSize",
    "Choose a less narrow reference image.": "errors.imageReferenceSize",
    "This Ollama image API supports text-to-image only. Choose an editing-capable model for reference images or masks.":
      "errors.imageTextOnly",
    "This Ollama image API supports text-to-image only; choose an editing-capable model for reference images or masks.":
      "errors.imageTextOnly",
    "Describe the image before enhancing the prompt.": "errors.describeImage",
    "Choose a local chat model in Brain → Models to enhance prompts.":
      "errors.chooseChatModel",
    "The suggestion was cut short. Try a shorter prompt.": "errors.promptCut",
    "The local model could not create a usable suggestion. Try again.":
      "errors.modelInvalid",
    "Source exceeds size limit": "errors.contentTooLarge",
    "Extracted artifact exceeds source limit": "errors.contentTooLarge",
    "Generated artifact exceeds source limit": "errors.contentTooLarge",
    "Artifact extraction supports files up to 50 MB": "errors.contentTooLarge",
    "Documents can be up to 500 MB": "errors.contentTooLarge",
    "PDFs can have up to 3000 pages": "errors.pdfTooLong",
    "Presentation must have 1 to 100 slides": "errors.slideCount",
    "Uploaded artifacts are read-only": "errors.readOnly",
    "Uploaded artifacts are read-only; download the original":
      "errors.readOnly",
    "Export is not available": "errors.exportFailed",
    "Unsupported export format": "errors.exportFailed",
    "Caption request is too large.": "errors.subtitleFile",
    "This upload is referenced by an import job and is retained for retry. Cancel the job to stop importing.":
      "errors.modelBusy",
    "Transcript preview unavailable.": "errors.transcriptMissing",
    "Review key already used": "errors.changedElsewhere",
    "Temporary document not found": "errors.documentMissing",
    "Temporary report not found": "errors.documentMissing",
    "Temporary report file not found": "errors.documentMissing",
    "Linked content not found": "errors.itemMissing",
    "Source note not found": "errors.itemMissing",
    "Source conversation not found": "errors.itemMissing",
    "Task not found": "errors.itemMissing",
    "RealESRGAN enhancement is available with Apple Silicon image generation.":
      "errors.chooseImageModel",
    "Section cannot be empty": "errors.sectionEmpty",
    "Sheet edit content must be valid JSON": "errors.sheetFormat",
    "Sheet must be a JSON object": "errors.sheetFormat",
    "A slide edit must contain exactly one slide": "errors.oneSlide",
    "Unknown section": "errors.changedElsewhere",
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
  [/^Web search could not be downloaded\./, "errors.searchDownload"],
  [/^Degoog is not part of the installed app yet\./, "errors.searchDegoog"],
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
  [/^AI engine error: [^\n]*\b(401|403)\b/, "errors.engineKey"],
  [/^AI engine error: [^\n]*\b429\b/, "errors.engineLimit"],
  [/^AI engine error: [^\n]*(\b404\b|not found)/i, "errors.engineModelMissing"],
  [/^AI engine error: [^\n]*\bmemory\b/i, "job.lowMemory"],
  [/^AI engine error: [^\n]*(timed? ?out)/i, "errors.responseTimeout"],
  [/^AI engine error:/, "errors.responseFailed"],
  [/: replacement must start with a # or ## /, "errors.sectionHeading"],
  [/^Cannot prepare a safe context budget: /, "errors.engineContext"],
  [/ could not accept the model's arguments after /, "errors.toolUse"],
  [/^\S+ is unavailable\. Check Brain → Tools\.$/, "errors.commandOff"],
  [/^Audit failed: /, "errors.modelUnavailable"],
  [/^(Report|\S+ file) not found: /, "errors.documentMissing"],
  [/^Google returned HTTP \d+/, "errors.keyRejected"],
  [/^Unexpected error validating key: /, "errors.keyRejected"],
  [/^Preview unavailable — LibreOffice /, "errors.libreOfficeMissing"],
  [/^Preview unavailable — /, "errors.previewFailed"],
  [/^The embedding model did not answer/, "errors.documentIndex"],
  [/^Document file missing on disk: /, "errors.documentMissing"],
  [/^pip install failed \(exit code /, "errors.installFailed"],
  [/^Cannot start \S+ Install the package manager/, "errors.installerMissing"],
  // From Python itself, for a ZIP file or a text that cannot be read.
  [
    /^(File is not a zip file|Bad magic number |'utf-8' codec )/,
    "errors.skillFile",
  ],
  [/^SKILL\.md frontmatter is not valid YAML/, "errors.skillHeader"],
  [/^Choose a \w+ under 20 MiB\./, "errors.imageTooLarge"],
  [/^Enable .+ in Brain → Tools → Image Generation\./, "errors.imagesOff"],
  [/^(There is not|Not) enough free (GPU )?memory\./, "job.lowMemory"],
  [
    /^(The image worker exited|The \S+ worker failed\.|Image generation could not finish \()/,
    "errors.imageFailed",
  ],
  [
    /^(Choose an installed Ollama image model|This Ollama image model is unavailable)/,
    "errors.ollamaImages",
  ],
];

const OFFLINE =
  /^(failed to fetch|load failed|fetch failed|networkerror\b.*|network error|cannot reach the server)\.?$/i;
const STATUS_NAMES = new Map(
  Object.entries({
    "not found": 404,
    "request entity too large": 413,
    "content too large": 413,
    "internal server error": 500,
    "bad gateway": 502,
    "service unavailable": 503,
    "gateway timeout": 504,
  }),
);
const STATUS =
  /^(?:HTTP|(?:[A-Za-z]+ )*request failed:?|error)\s*\(?(\d{3})\)?\.?$/i;
const UNREADABLE =
  /^(?:Invalid [a-z ]+ (?:response|inventory|options|progress|stream|settings)\.|Unexpected (?:token|end of JSON)\b.*|JSON\.parse:.*|Could not (?:load|refresh|edit|switch|select) [a-z ]+\.?|[A-Z][a-z]+ request (?:could not finish|failed)\.|No response(?: body)?)$/;

/** What this app says itself when a request goes wrong. */
const APP_MESSAGES = new Map(
  Object.entries({
    "Request timed out. The AI may be loading - please try again.":
      "errors.responseTimeout",
    "The original chat execution is no longer available; refusing to mix responses from another request.":
      "errors.responseFailed",
    "Could not save voice settings": "errors.settingsFailed",
    "Global search failed.": "errors.searchFailed",
    "Could not create project chat.": "errors.unexpected",
    "Audio queue is full.": "errors.queueFull",
    "The queue is full. Wait for an image to finish.": "errors.queueFull",
    "Cancel this file and wait for it to stop before removing it.":
      "errors.waitForConversion",
    "Selected section changed. Generate a new proposal.":
      "errors.selectionChanged",
    "Choose ordered subtitle cues that fit this video.": "errors.subtitleFile",
    "Conversion ended before the file was ready.": "errors.conversionFailed",
    "Media conversion request failed.": "errors.conversionFailed",
    "Image generation failed.": "errors.imageFailed",
    "Image generation ended before a result was saved.": "errors.imageFailed",
    "Could not prepare Klein.": "errors.modelPreparation",
    "Model preparation ended before completion.": "errors.modelPreparation",
    "Voice request could not finish. Please retry.": "errors.voiceFailed",
    "Voice preview is unavailable.": "errors.voiceFailed",
    "Voice import failed": "errors.voiceFailed",
    "Audio generation failed.": "errors.voiceFailed",
    "Video request failed. Please retry.": "errors.videoFailed",
    "Subtitle alignment setup did not complete.": "errors.alignmentFailed",
  }),
);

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
  if (status === 413) return t("errors.contentTooLarge");
  if (!message || status || UNREADABLE.test(message))
    return fallback || t("errors.unexpected");
  const key =
    SERVER_MESSAGES.get(message) ??
    APP_MESSAGES.get(message) ??
    SERVER_PATTERNS.find(([pattern]) => pattern.test(message))?.[1];
  return key ? t(key) : message;
}

import { errorText } from "./errorText.ts";
import { t } from "@/store/settingsStore";

/** Progress messages from the server, grouped by what they mean to people. */
const STEPS: [RegExp, string][] = [
  [/^Waiting for /, "job.waiting"],
  [/^Installed and ready/, "job.ready"],
  [/^Installed and registered/, "job.installed"],
  [/^Model registered/, "job.installed"],
  [/^(Host runtime restarted|Host stopped)/, "job.hostStopped"],
  [/^Cancelled\. Downloaded data/, "job.downloadCancelled"],
  [/^Model installation failed/, "job.installFailed"],
  [/^(Importing |Generated import|writing manifest)/, "job.import"],
  [/^(Downloaded |pulling )/, "job.download"],
  [/^(Using cached|Using local|Verified|verifying) /, "job.check"],
  [/^(Preparing isolated |Installing .* runtime)/, "job.tools"],
  [/^Downloading .*upscaler/, "job.downloadUpscaler"],
  [/^Downloading /, "job.download"],
  [/^(Checking cached|Verifying|Reusing) /, "job.check"],
  [/^(Loading |Video runtime ready)/, "job.load"],
  [/^Freeing memory/, "job.memory"],
  [/^(Understanding your|Encoding motion prompt)/, "job.prompt"],
  [/^Encoding starting frame/, "job.startImage"],
  [/^Generating frame motion/, "job.frames"],
  [/^Generating video/, "job.video"],
  [/^(Editing selected area|Combining reference)/, "job.edit"],
  [/^Generating /, "job.image"],
  [/^Decoding video/, "job.decode"],
  [/^(Upscaling|Enhancing detail)/, "job.upscale"],
  [/^(Finding the new object|Preparing accurate object)/, "job.objects"],
  [/^Matching the edited background/, "job.blend"],
  [/^Preparing video$/, "job.prepareVideo"],
  [/^Resuming video/, "job.resumeVideo"],
  [/^Saving video/, "job.saveVideo"],
  [/^Exporting edited video/, "job.exportVideo"],
  [/^Video ready/, "job.videoReady"],
  [/^Preparing /, "job.prepare"],
  [/^Extracting audio/, "job.audio"],
  [/^Transcribing audio/, "job.transcribe"],
  [/^Aligning subtitle/, "job.align"],
  [/^Transcript ready/, "job.transcriptReady"],
  [/^Cancelling /, "job.cancelling"],
  [/^Cancelled$/, "job.cancelled"],
  [/^(Free at least 1 GiB|.*not enough free (GPU )?memory)/i, "job.lowMemory"],
  [/^The queue is full/, "job.queueFull"],
  [/^Image generation (could not finish|failed)/, "job.imageFailed"],
  [
    /^(The )?image (generation runtime is incomplete|model is not ready)/i,
    "job.imageSetup",
  ],
  [/^Video (processing|runtime) failed/, "job.videoFailed"],
  [/^The runtime restarted before/, "job.restarted"],
  [/^Subtitle alignment/, "job.alignFailed"],
  [/^Transcription failed/, "job.transcribeFailed"],
  [/^Transcription was interrupted/, "job.transcribeInterrupted"],
];

/** What a job is doing, or why it failed, in the language of the interface. */
export function jobText(message: string): string {
  if (!message) return "";
  const saved = /^Saved segment (\d+) of (\d+)$/.exec(message);
  if (saved) return t("job.partSaved", { part: saved[1], total: saved[2] });
  // "Generating segment 2 of 3 · Loading model"
  const [, part, total, step] =
    /^Generating segment (\d+) of (\d+)(?: · (.*))?$/.exec(message) ?? [];
  if (part) {
    const label = t("job.part", { part, total });
    return step ? `${label} · ${jobText(step)}` : label;
  }
  const detail = /^Generating video · (.+)$/.exec(message);
  if (detail) return jobText(detail[1]);
  const key = STEPS.find(([pattern]) => pattern.test(message))?.[1];
  if (!key) return errorText(message, message);
  const count = /\b\d+\/\d+(?=\)?$)/.exec(message);
  return count ? `${t(key)} · ${count[0]}` : t(key);
}

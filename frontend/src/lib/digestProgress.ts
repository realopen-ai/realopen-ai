import { errorText } from "@/lib/errorText";
import { t } from "@/store/settingsStore";

const STAGES = {
  started: "documents.stage.started",
  extracting_text: "documents.stage.reading",
  extracting_images: "documents.stage.reading",
  chunking: "documents.stage.preparing",
  describing_images: "documents.stage.images",
  embedding: "documents.stage.indexing",
  persisting: "documents.stage.saving",
  done: "workspace.documents.done",
} as const;

/** What is happening to a document being added, in the app language. */
export function digestText(progress: {
  stage: string;
  details?: string | null;
}): string {
  const { stage } = progress;
  const details = progress.details ?? "";
  if (stage === "error")
    return errorText(details.replace(/^Digestion failed: /, ""));
  const text = t(STAGES[stage as keyof typeof STAGES] ?? STAGES.started);
  // Images described and scanned pages read, but not numbers in a file name.
  const count = /^(?:Image|Reading scanned page) (\d+\/\d+)$/.exec(
    details,
  )?.[1];
  return count ? `${text} ${count}` : text;
}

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
  // Images described, pages read and passages done, but not numbers in a file name.
  const count =
    /^(?:Image|Embedding|Reading(?: scanned)? page) (\d+\/\d+)$/.exec(
      details,
    )?.[1];
  return count ? `${text} ${count}` : text;
}

const isFinished = (stage: string) => stage === "done" || stage === "error";

/**
 * The last progress of each file. A name seen again after its file is
 * finished is another file, so a failure is not hidden by a later success.
 */
export function progressByFile<T extends { filename: string; stage: string }>(
  items: T[],
): T[] {
  const files: T[] = [];
  const last = new Map<string, number>();
  for (const item of items) {
    const index = last.get(item.filename);
    if (
      index === undefined ||
      (isFinished(files[index].stage) && files[index].stage !== item.stage)
    ) {
      last.set(item.filename, files.length);
      files.push(item);
    } else files[index] = item;
  }
  return files;
}

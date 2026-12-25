import type { DocumentDTO, uploadDocumentStream } from "@/api/documentsClient";
import { errorText } from "@/lib/errorText";
import { t } from "@/store/settingsStore";

export interface FailedUpload {
  file: File;
  message: string;
}

/** Adds documents one after the other; one that fails does not stop the rest. */
export async function uploadDocuments(
  files: File[],
  options: Omit<
    Parameters<typeof uploadDocumentStream>[1],
    "onDone" | "onError"
  > & {
    upload: typeof uploadDocumentStream;
    onStart?: (file: File) => void;
    onAdded?: (document: DocumentDTO) => unknown;
  },
): Promise<FailedUpload[]> {
  const { upload, onStart, onAdded, ...rest } = options;
  const failed: FailedUpload[] = [];
  for (const file of files) {
    onStart?.(file);
    let added: DocumentDTO | undefined;
    let problem: unknown;
    try {
      await upload(file, {
        ...rest,
        onDone: (document) => {
          added = document;
        },
        onError: (message) => {
          problem = message;
        },
      });
      if (added) await onAdded?.(added);
    } catch (error) {
      problem = error;
      added = undefined;
    }
    if (!added)
      failed.push({
        file,
        message: errorText(problem, t("notebooks.uploadFailed")),
      });
  }
  return failed;
}

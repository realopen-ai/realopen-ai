import type { AttachedFile } from "@/lib/chatDrafts";

/** The documents that the server can read, as a file picker wants them. */
export const DOCUMENT_TYPES =
  ".pdf,.txt,.md,.markdown,.csv,.tsv,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.docm,.xlsm,.pptm,.odt,.ods,.odp,.rtf";

const EXTENSIONS = DOCUMENT_TYPES.split(",");

/** Sorts files into images and documents, and names those that are neither. */
export function sortFiles(files: Iterable<File>): {
  accepted: Pick<AttachedFile, "file" | "type">[];
  refused: string[];
} {
  const accepted: Pick<AttachedFile, "file" | "type">[] = [];
  const refused: string[] = [];
  for (const file of files) {
    const name = file.name.toLowerCase();
    if (EXTENSIONS.some((extension) => name.endsWith(extension)))
      accepted.push({ file, type: "document" });
    // The server cannot open drawings.
    else if (file.type.startsWith("image/") && file.type !== "image/svg+xml")
      accepted.push({ file, type: "image" });
    else refused.push(file.name);
  }
  return { accepted, refused };
}

/** The documents among *files*, and the names of the others. */
export function sortDocuments(files: Iterable<File>): {
  documents: File[];
  refused: string[];
} {
  const { accepted, refused } = sortFiles(files);
  const isDocument = (type: string) => type === "document";
  return {
    documents: accepted.filter((f) => isDocument(f.type)).map((f) => f.file),
    refused: [
      ...accepted.filter((f) => !isDocument(f.type)).map((f) => f.file.name),
      ...refused,
    ],
  };
}

/**
 * The files of a paste, or none when its text is meant: Word and Excel add a
 * picture of what was copied.
 */
export function pastedFiles(
  data: Pick<DataTransfer, "files" | "types">,
): File[] {
  const isOffice =
    data.types.includes("text/plain") &&
    (data.types.includes("text/html") || data.types.includes("text/rtf"));
  return isOffice ? [] : Array.from(data.files);
}

import { plainMarkdown } from "./plainMarkdown.ts";

/**
 * Text of a short Markdown excerpt for a card. An excerpt is cut off and has
 * lost its line breaks, so marks can be alone or in the middle of a line.
 */
export function plainExcerpt(markdown: string): string {
  return plainMarkdown(markdown.replace(/`{3,}[\w+#-]*/g, " "))
    .replace(/(^|\s)#{1,6}(?=\s)/g, "$1")
    .replace(/\*\*|~~/g, "")
    .replace(/(^|\s)(-{3,}|\|[\s:|-]*\|)(?=\s|$)/g, "$1")
    .replace(/\s*\|\s*/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

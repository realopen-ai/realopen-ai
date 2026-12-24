/** Text without its Markdown marks. "5 * 3 * 2" and "snake_case" stay as they are. */
export function plainMarkdown(text: string): string {
  return text
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^[ \t]{0,3}(?:#{1,6}|>)[ \t]+/gm, "")
    .replace(/^([ \t]*)[-*+][ \t]+(?:\[[ xX]\][ \t]+)?/gm, "$1")
    .replace(/(\*{1,3}|~~)(?=\S)([^\n]*?\S)\1/g, "$2")
    .replace(
      /(?<![\p{L}\p{N}_])(_{1,2})(?=\S)([^\n]*?\S)\1(?![\p{L}\p{N}_])/gu,
      "$2",
    )
    .replace(/`+([^`\n]+)`+/g, "$1");
}

const CODE_AND_LINKS =
  /```[\s\S]*?(?:```|$)|`[^`\n]*`|\]\([^)\s]*\)|https?:\/\/\S+/g;
const RIGHT_TO_LEFT_LETTERS =
  /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}]/gu;

/**
 * The direction to show a text in, whatever the interface language is.
 *
 * `dir="auto"` only looks at the first letter, so an Arabic answer that starts
 * with "Docker" would read from the left. Text without letters follows the
 * interface: an empty field keeps its placeholder where the reader expects it.
 */
export function textDirection(
  text: string | null | undefined,
): "ltr" | "rtl" | undefined {
  if (!text) return undefined;
  const written = text.replace(CODE_AND_LINKS, " ");
  const letters = written.match(/\p{L}/gu)?.length ?? 0;
  if (!letters) return undefined;
  const rightToLeft = written.match(RIGHT_TO_LEFT_LETTERS)?.length ?? 0;
  // Arabic answers often hold many English names.
  return rightToLeft * 3 > letters ? "rtl" : "ltr";
}

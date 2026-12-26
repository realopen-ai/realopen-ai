/**
 * What a link in an answer leads to.
 *
 * Models invent links to files, such as file:///… or just "report.xlsx".
 * Following one would load the app again, so these are shown as text.
 */
export function answerLink(
  href: string | undefined,
  page: string,
): "none" | "app" | "outside" {
  if (!href) return "none";
  if (href.startsWith("#")) return "app"; // a footnote
  try {
    const { protocol } = new URL(href);
    if (protocol === "mailto:" || protocol === "tel:") return "app";
    if (protocol !== "http:" && protocol !== "https:") return "none";
  } catch {
    if (!href.startsWith("/")) return "none";
  }
  try {
    return new URL(href, page).origin === new URL(page).origin
      ? "app"
      : "outside";
  } catch {
    return "none";
  }
}

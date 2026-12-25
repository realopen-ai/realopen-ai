/**
 * Host of an image that is not served by the app, or null for the app's own.
 *
 * A web page or a file can make a model write an image address that carries
 * private text to its owner. Loading it is enough to send it, so the reader
 * decides about these.
 */
export function outsideImageHost(src: string, page: string): string | null {
  try {
    const url = new URL(src, page);
    if (url.protocol === "data:" || url.protocol === "blob:") return null;
    return url.origin === new URL(page).origin ? null : url.host || src;
  } catch {
    return src;
  }
}

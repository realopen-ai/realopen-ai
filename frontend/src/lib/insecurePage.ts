/**
 * Browsers turn some features off on plain http:// pages, except on the
 * computer itself (localhost). RealOpen-AI opened from a phone or another
 * computer of the network is such a page.
 */

/** Like `crypto.randomUUID()`, which such pages do not have. */
export function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0"));
  return hex.join("").replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-");
}

/** Copy a text. False when the browser refuses. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // The older way still works there. The field sits in an open dialog, if
    // there is one: outside of it the field cannot take the focus.
    const focused = document.activeElement as HTMLElement | null;
    const field = document.createElement("textarea");
    field.value = text;
    field.readOnly = true;
    field.style.position = "fixed";
    field.style.opacity = "0";
    (focused?.closest("[role=dialog]") ?? document.body).append(field);
    field.select();
    try {
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      field.remove();
      focused?.focus({ preventScroll: true });
    }
  }
}

/** Whether this page may not use the microphone, whatever the permission. */
export function microphoneBlocked(): boolean {
  return !navigator.mediaDevices;
}

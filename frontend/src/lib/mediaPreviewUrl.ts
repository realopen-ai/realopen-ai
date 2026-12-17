/** Only local media blobs and canonical Studio media endpoints may be embedded. */
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function mediaPreviewUrl(
  value: string,
  origin: string,
): string | undefined {
  const local =
    /^\/api\/studio\/converter\/([0-9a-f-]{36})\/download\?preview=true$/.exec(
      value,
    );
  if (local && uuid.test(local[1])) {
    return `/api/studio/converter/${encodeURIComponent(local[1])}/download?preview=true`;
  }
  const audio = /^\/api\/studio\/audio\/([0-9a-f-]{36})\/audio$/.exec(value);
  if (audio && uuid.test(audio[1]))
    return `/api/studio/audio/${encodeURIComponent(audio[1])}/audio`;
  const original =
    /^\/api\/studio\/audio-enhance\/([0-9a-f-]{36})\/original$/.exec(value);
  if (original && uuid.test(original[1]))
    return `/api/studio/audio-enhance/${encodeURIComponent(original[1])}/original`;
  const video = /^\/api\/studio\/video\/assets\/([0-9a-f-]{36})\/media$/.exec(
    value,
  );
  if (video && uuid.test(video[1]))
    return `/api/studio/video/assets/${encodeURIComponent(video[1])}/media`;
  const transcript =
    /^\/api\/studio\/transcripts\/([0-9a-f-]{36})\/preview$/.exec(value);
  if (transcript && uuid.test(transcript[1]))
    return `/api/studio/transcripts/${encodeURIComponent(transcript[1])}/preview`;
  try {
    const base = new URL(origin);
    if (!["http:", "https:"].includes(base.protocol) || base.origin !== origin)
      return;
    const prefix = `blob:${base.origin}/`;
    if (!value.startsWith(prefix)) return;
    const ident = value.slice(prefix.length);
    if (!uuid.test(ident)) return;
    // Reconstruct a canonical URL rather than forwarding DOM-derived text to src.
    return `blob:${encodeURI(base.origin)}/${encodeURIComponent(ident)}`;
  } catch {
    return;
  }
}

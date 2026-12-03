/** Build application-owned video links from a persisted asset identifier. */
export function chatVideoResult(value: { type: string; id?: string }) {
  if (
    value.type !== "video" ||
    !value.id ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
      value.id,
    )
  )
    return;
  const id = encodeURIComponent(value.id);
  return {
    media: `/api/studio/video/assets/${id}/media`,
    download: `/api/studio/video/assets/${id}/media?download=true`,
    studio: `/studio?mode=video&video=${id}`,
  };
}

import { subtitleError, type SubtitleCue } from "../lib/subtitleCues.ts";
export interface Transcript {
  subtitles?: boolean;
  cues?: SubtitleCue[];
  subtitle_timing?: "estimated" | "edited" | null;
  preview?: { kind: "audio" | "video"; media_type: string } | null;
  preview_url?: string;
  id: string;
  name: string;
  created_at: string;
  state:
    "waiting" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
  message: string;
  percent: number;
  duration: number;
  model: string;
  text?: string;
  edited?: boolean;
}
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const transcriptionPending = (value: Transcript) =>
  ["waiting", "running", "cancelling"].includes(value.state);
export function parseTranscript(value: unknown): Transcript {
  const item = value as Transcript;
  if (
    !item ||
    !uuid.test(item.id) ||
    typeof item.name !== "string" ||
    typeof item.message !== "string" ||
    ![
      "waiting",
      "running",
      "cancelling",
      "completed",
      "failed",
      "cancelled",
    ].includes(item.state) ||
    !Number.isFinite(item.duration) ||
    item.duration <= 0 ||
    !Number.isFinite(item.percent) ||
    (item.text !== undefined && typeof item.text !== "string")
  )
    throw new Error("Invalid transcript response.");
  if (
    item.cues !== undefined &&
    (!Array.isArray(item.cues) ||
      item.cues.some(
        (cue) =>
          !cue ||
          typeof cue.id !== "string" ||
          typeof cue.text !== "string" ||
          !Number.isFinite(cue.start) ||
          !Number.isFinite(cue.end),
      ) ||
      subtitleError(item.cues, item.duration))
  )
    throw new Error("Invalid subtitle response.");
  if (
    item.preview_url !== undefined &&
    item.preview_url !== `/api/studio/transcripts/${item.id}/preview`
  )
    throw new Error("Invalid preview URL.");
  return item;
}
const base = "/api/studio/transcripts";
async function request(path: string, init?: RequestInit) {
  const response = await fetch(base + path, init);
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(
      typeof value?.detail === "string"
        ? value.detail
        : "Transcription request failed.",
    );
  }
  return response;
}
function idPath(id: string) {
  if (!uuid.test(id)) throw new Error("Invalid transcript id.");
  return `/${id}`;
}
export const transcriptionClient = {
  async config(
    signal?: AbortSignal,
  ): Promise<{ ready: boolean; enabled: boolean; ffmpeg: boolean }> {
    return (await request("/config", { signal })).json();
  },
  async history(signal?: AbortSignal) {
    const data = await (await request("", { signal })).json();
    if (!Array.isArray(data.items))
      throw new Error("Invalid transcript history.");
    return data.items.map(parseTranscript) as Transcript[];
  },
  async get(id: string, signal?: AbortSignal) {
    return parseTranscript(
      await (await request(idPath(id), { signal })).json(),
    );
  },
  async upload(file: File, subtitles = false) {
    const form = new FormData();
    form.append("file", file);
    return parseTranscript(
      await (
        await request(`/upload?subtitles=${subtitles ? "true" : "false"}`, {
          method: "POST",
          body: form,
        })
      ).json(),
    );
  },
  async create(source: {
    audio_id?: string;
    video_id?: string;
    subtitles?: boolean;
  }) {
    for (const id of [source.audio_id, source.video_id]) if (id) idPath(id);
    return parseTranscript(
      await (
        await request("", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(source),
        })
      ).json(),
    );
  },
  async cancel(id: string) {
    return parseTranscript(
      await (await request(idPath(id) + "/cancel", { method: "POST" })).json(),
    );
  },
  async save(id: string, text: string) {
    return parseTranscript(
      await (
        await request(idPath(id), {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
        })
      ).json(),
    );
  },
  async saveCues(id: string, cues: SubtitleCue[]) {
    return parseTranscript(
      await (
        await request(idPath(id), {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cues }),
        })
      ).json(),
    );
  },
  async delete(id: string) {
    await request(idPath(id), { method: "DELETE" });
  },
  exportUrl(id: string, format: "txt" | "json" | "srt" | "vtt") {
    if (!["txt", "json", "srt", "vtt"].includes(format))
      throw new Error("Invalid export format.");
    return base + idPath(id) + `/export?format=${format}`;
  },
};

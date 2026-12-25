export interface AudioClip {
  id: string;
  text: string;
  voice: string;
  duration: number;
  created_at: string;
  audio_url: string;
  original_url?: string;
  normalized?: boolean;
  /** Missing on clips enhanced before pauses could be shortened. */
  original_duration?: number;
}
export interface SpeechInput {
  text: string;
  voice: string;
}
export type NoiseReduction = "off" | "light" | "medium" | "strong";
export type PauseLength = "off" | "natural" | "tight";
export type AudioExportFormat = "wav" | "mp3" | "flac";
export interface AudioExportCapabilities {
  ffmpeg_available: boolean;
  formats: { id: AudioExportFormat; available: boolean }[];
}
export function parseAudioExportCapabilities(
  value: unknown,
): AudioExportCapabilities {
  const result = value as AudioExportCapabilities | null;
  if (
    !result ||
    typeof result.ffmpeg_available !== "boolean" ||
    !Array.isArray(result.formats) ||
    result.formats.length !== 3 ||
    new Set(result.formats.map((item) => item?.id)).size !== 3 ||
    !result.formats.every(
      (item) =>
        item &&
        ["wav", "mp3", "flac"].includes(item.id) &&
        typeof item.available === "boolean",
    )
  )
    throw new Error("Invalid audio export options.");
  return result;
}
async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, init);
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(
      typeof value?.detail === "string"
        ? value.detail
        : "Audio request could not finish.",
    );
  }
  return response;
}
export function parseAudioClip(value: unknown): AudioClip {
  const clip = value as AudioClip | null;
  if (
    !clip ||
    typeof clip.id !== "string" ||
    !/^[0-9a-f-]{36}$/i.test(clip.id) ||
    typeof clip.text !== "string" ||
    typeof clip.voice !== "string" ||
    typeof clip.duration !== "number" ||
    !Number.isFinite(clip.duration) ||
    clip.duration <= 0 ||
    typeof clip.created_at !== "string" ||
    !Number.isFinite(Date.parse(clip.created_at)) ||
    clip.audio_url !== `/api/studio/audio/${clip.id}/audio` ||
    (clip.original_url !== undefined &&
      (clip.original_url !== `/api/studio/audio-enhance/${clip.id}/original` ||
        typeof clip.normalized !== "boolean" ||
        (clip.original_duration !== undefined &&
          !(
            Number.isFinite(clip.original_duration) &&
            clip.original_duration > 0
          ))))
  )
    throw new Error("Invalid saved audio response.");
  return clip;
}
/** Seconds removed from the pauses of an enhanced clip. */
export const removedSeconds = (clip: AudioClip) =>
  Math.max(0, (clip.original_duration ?? clip.duration) - clip.duration);
export const audioClient = {
  async enhance(
    source: File | string,
    noise: NoiseReduction,
    normalize: boolean,
    pauses: PauseLength,
    signal: AbortSignal,
  ) {
    const body = new FormData();
    if (typeof source === "string") body.set("clip_id", source);
    else body.set("file", source);
    body.set("noise", noise);
    body.set("normalize", String(normalize));
    body.set("pauses", pauses);
    const response = await request("/api/studio/audio-enhance/upload", {
      method: "POST",
      body,
      signal,
    });
    return parseAudioClip(await response.json());
  },
  async generate(input: SpeechInput, signal: AbortSignal) {
    return parseAudioClip(
      await (
        await request("/api/studio/audio", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(input),
          signal,
        })
      ).json(),
    );
  },
  async exportCapabilities(signal?: AbortSignal) {
    return parseAudioExportCapabilities(
      await (await request("/api/studio/audio-formats", { signal })).json(),
    );
  },
  async export(id: string, format: AudioExportFormat, signal: AbortSignal) {
    if (!["wav", "mp3", "flac"].includes(format))
      throw new Error("Invalid audio export format.");
    const response = await request(
      `/api/studio/audio/${encodeURIComponent(id)}/export?format=${format}`,
      { signal },
    );
    // Names with other letters than a-z are sent encoded.
    const [, plain, encoded] =
      /filename(?:="([a-z0-9.-]+)"|\*=UTF-8''([\w.%-]+)$)/.exec(
        response.headers.get("Content-Disposition") || "",
      ) ?? [];
    const suggested = encoded ? decodeURIComponent(encoded) : plain;
    return {
      blob: await response.blob(),
      filename: suggested || `speech.${format}`,
    };
  },
  async history(
    offset = 0,
    signal?: AbortSignal,
  ): Promise<{ items: AudioClip[]; more: boolean }> {
    const value = await (
      await request(`/api/studio/audio?offset=${offset}`, { signal })
    ).json();
    if (!Array.isArray(value.items) || typeof value.more !== "boolean")
      throw new Error("Invalid audio library response.");
    return { items: value.items.map(parseAudioClip), more: value.more };
  },
  async detail(id: string, signal?: AbortSignal) {
    return parseAudioClip(
      await (
        await request(`/api/studio/audio/${encodeURIComponent(id)}`, { signal })
      ).json(),
    );
  },
  async delete(id: string) {
    await request(`/api/studio/audio/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },
};

export interface AudioClip {
  id: string;
  text: string;
  voice: string;
  duration: number;
  created_at: string;
  audio_url: string;
}
export interface SpeechInput {
  text: string;
  voice: string;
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
    clip.audio_url !== `/api/studio/audio/${clip.id}/audio`
  )
    throw new Error("Invalid saved audio response.");
  return clip;
}
export const audioClient = {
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

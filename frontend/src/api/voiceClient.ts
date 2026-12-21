export interface CatalogVoice {
  id: string;
  voice: string;
  name: string;
  custom: boolean;
  status: "ready" | "needs_preparation" | "unknown";
}
export interface VoiceCatalog {
  voices: CatalogVoice[];
  management_available: boolean;
}
async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, init);
  if (!response.ok) {
    const reason = await response.json().catch(() => null);
    throw new Error(
      typeof reason?.detail === "string"
        ? reason.detail
        : "Voice request could not finish. Please retry.",
    );
  }
  return response;
}
export function voicesChanged() {
  if (typeof window !== "undefined")
    window.dispatchEvent(new Event("realopen-voices-changed"));
}
export const voiceClient = {
  async catalog(signal?: AbortSignal): Promise<VoiceCatalog> {
    const value = await (
      await request("/api/voice/catalog", { signal })
    ).json();
    if (
      !value ||
      !Array.isArray(value.voices) ||
      typeof value.management_available !== "boolean" ||
      !value.voices.every(
        (voice: CatalogVoice) =>
          typeof voice.id === "string" &&
          typeof voice.voice === "string" &&
          typeof voice.name === "string" &&
          typeof voice.custom === "boolean" &&
          ["ready", "needs_preparation", "unknown"].includes(voice.status),
      )
    )
      throw new Error("Invalid voice catalog response.");
    return value;
  },
  async prepare(voice: string, signal: AbortSignal) {
    await request("/api/voice/prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voice }),
      signal,
    });
  },
  async preview(voice: string, signal: AbortSignal) {
    const response = await request("/api/voice/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voice }),
      signal,
    });
    if (!response.headers.get("content-type")?.startsWith("audio/wav"))
      throw new Error("Voice preview is unavailable.");
    const blob = await response.blob();
    signal.throwIfAborted();
    return blob;
  },
  async rename(id: string, name: string) {
    await request(`/api/voice/voices/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    voicesChanged();
  },
  async delete(id: string) {
    await request(`/api/voice/voices/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
    voicesChanged();
  },
};

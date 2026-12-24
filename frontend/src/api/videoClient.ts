import { parseCaptionCues, type VideoCaptions } from "../lib/videoCaptions.ts";
export interface VideoAsset {
  id: string;
  name: string;
  origin: "upload" | "generated" | "edit";
  created_at: string;
  width: number;
  height: number;
  duration: number;
  size: number;
  audio: boolean;
  media_type: string;
  media_url: string;
  thumbnail_url: string;
  recipe: Record<string, unknown>;
}
export interface VideoModel {
  id: string;
  label: string;
  default: boolean;
  eligible: boolean;
  installed: boolean;
  reason: string;
  steps: number;
  precision: string;
  evidence: "local" | "public";
  continuation?: boolean;
}
export interface VideoConfig {
  eligible: boolean;
  installed: boolean;
  enabled: boolean;
  editing_ready: boolean;
  captions?: { soft: boolean; burn: boolean };
  model: string;
  models: VideoModel[];
}
export interface VideoJob {
  id: string;
  operation: "generate" | "edit" | "continue";
  state:
    "waiting" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
  created_at: string;
  message: string;
  percent?: number;
  segment?: number;
  segments?: number;
  can_resume?: boolean;
  step?: number;
  steps?: number;
  parameters: Record<string, unknown>;
  result: VideoAsset | null;
}
export interface VideoCrop {
  x: number;
  y: number;
  width: number;
  height: number;
}
export interface VideoColor {
  brightness: number;
  contrast: number;
  saturation: number;
}
export const neutralColor: VideoColor = {
  brightness: 1,
  contrast: 1,
  saturation: 1,
};
/** The CSS filter that shows the colors the export will have. */
export const colorFilter = (color?: VideoColor | null) =>
  color && Object.values(color).some((value) => value !== 1)
    ? `brightness(${color.brightness}) contrast(${color.contrast}) saturate(${color.saturation})`
    : undefined;
export type VideoStrength = "off" | "light" | "strong";
export interface VideoEdit {
  denoise?: VideoStrength;
  sharpen?: VideoStrength;
  color?: VideoColor | null;
  captions?: VideoCaptions | null;
  start: number;
  end: number | null;
  crop: VideoCrop | null;
  speed: number;
  audio: "keep" | "mute" | "replace";
  audio_clip_id: string | null;
  audio_upload_id: string | null;
  quality: "balanced" | "high";
  scale: "original" | "720p";
}
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const finite = (v: unknown) =>
  typeof v === "number" && Number.isFinite(v) && v >= 0;
export function parseVideo(value: unknown): VideoAsset {
  const v = value as VideoAsset;
  if (
    !v ||
    !uuid.test(v.id) ||
    typeof v.name !== "string" ||
    !["upload", "generated", "edit"].includes(v.origin) ||
    typeof v.created_at !== "string" ||
    !Number.isFinite(Date.parse(v.created_at)) ||
    ![v.width, v.height, v.duration, v.size].every(finite) ||
    !v.width ||
    !v.height ||
    !v.duration ||
    typeof v.audio !== "boolean" ||
    typeof v.media_type !== "string" ||
    v.media_url !== `/api/studio/video/assets/${v.id}/media` ||
    v.thumbnail_url !== `/api/studio/video/assets/${v.id}/thumbnail` ||
    !v.recipe ||
    typeof v.recipe !== "object"
  )
    throw new Error("Invalid video response.");
  return v;
}
export function parseVideoJob(value: unknown): VideoJob {
  const v = value as VideoJob;
  if (
    !v ||
    !uuid.test(v.id) ||
    !["generate", "edit", "continue"].includes(v.operation) ||
    (v.can_resume !== undefined && typeof v.can_resume !== "boolean") ||
    ![
      "waiting",
      "running",
      "cancelling",
      "completed",
      "failed",
      "cancelled",
    ].includes(v.state) ||
    typeof v.message !== "string" ||
    typeof v.created_at !== "string" ||
    !Number.isFinite(Date.parse(v.created_at)) ||
    !v.parameters ||
    typeof v.parameters !== "object"
  )
    throw new Error("Invalid video job.");
  if (v.result) parseVideo(v.result);
  return v;
}
const base = "/api/studio/video";
async function request(path: string, init?: RequestInit) {
  const response = await fetch(base + path, init);
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(
      typeof value?.detail === "string"
        ? value.detail
        : "Video request failed. Please retry.",
    );
  }
  return response.status === 204 ? null : response.json();
}
const json = (value: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(value),
});
export const videoClient = {
  async config(signal?: AbortSignal): Promise<VideoConfig> {
    const v = await request("/config", { signal });
    if (
      !v ||
      ![v.eligible, v.installed, v.enabled, v.editing_ready].every(
        (x) => typeof x === "boolean",
      )
    )
      throw new Error("Invalid video readiness response.");
    if (
      !Array.isArray(v.models) ||
      !v.models.every(
        (m: VideoModel) =>
          m &&
          typeof m.id === "string" &&
          /^ltx:[A-Za-z0-9/_.-]+$/.test(m.id) &&
          typeof m.label === "string" &&
          [m.default, m.eligible, m.installed].every(
            (value) => typeof value === "boolean",
          ) &&
          (m.continuation === undefined ||
            typeof m.continuation === "boolean") &&
          typeof m.reason === "string" &&
          [8, 30].includes(m.steps) &&
          typeof m.precision === "string" &&
          ["local", "public"].includes(m.evidence),
      )
    )
      throw new Error("Invalid video model catalogue.");
    return v;
  },
  async history(
    offset = 0,
    signal?: AbortSignal,
  ): Promise<{ items: VideoAsset[]; more: boolean }> {
    const v = await request(`/assets?offset=${offset}`, { signal });
    if (!Array.isArray(v?.items) || typeof v.more !== "boolean")
      throw new Error("Invalid video history.");
    return { items: v.items.map(parseVideo), more: v.more };
  },
  async detail(id: string) {
    if (!uuid.test(id)) throw new Error("Invalid video id.");
    return parseVideo(await request(`/assets/${id}`));
  },
  async upload(file: File) {
    const body = new FormData();
    body.append("file", file);
    return parseVideo(await request("/upload", { method: "POST", body }));
  },
  async importCaptions(file: File, signal?: AbortSignal) {
    const body = new FormData();
    body.append("file", file);
    const value = await request("/subtitles/import", {
      method: "POST",
      body,
      signal,
    });
    return parseCaptionCues(value?.cues, 1800);
  },
  async generate(value: {
    prompt: string;
    model?: string;
    image?: string;
    image_id?: string;
    seconds: number;
    seed: number | null;
  }) {
    return parseVideoJob(await request("/generate", json(value)));
  },
  async extend(value: {
    source_id: string;
    prompt: string;
    model?: string;
    seconds: number;
    seed: number | null;
  }) {
    if (!uuid.test(value.source_id)) throw new Error("Invalid video id.");
    return parseVideoJob(await request("/continue", json(value)));
  },
  async edit(source_id: string, options: VideoEdit) {
    return parseVideoJob(await request("/edit", json({ source_id, options })));
  },
  async jobs(signal?: AbortSignal): Promise<VideoJob[]> {
    const v = await request("/jobs", { signal });
    if (!Array.isArray(v?.items)) throw new Error("Invalid video queue.");
    return v.items.map(parseVideoJob);
  },
  async cancel(id: string) {
    if (!uuid.test(id)) throw new Error("Invalid video id.");
    return parseVideoJob(
      await request(`/jobs/${id}/cancel`, { method: "POST" }),
    );
  },
  async retry(id: string) {
    if (!uuid.test(id)) throw new Error("Invalid video id.");
    return parseVideoJob(
      await request(`/jobs/${id}/retry`, { method: "POST" }),
    );
  },
  async delete(id: string) {
    if (!uuid.test(id)) throw new Error("Invalid video id.");
    await request(`/assets/${id}`, { method: "DELETE" });
  },
};

import type { ImageGeneration, ImageModel } from "@/api/imagesClient";
import type { VideoAsset } from "@/api/videoClient";

/** Studio images and videos as entries of a thumbnail picker. */
export const imageItems = (images: ImageGeneration[]) =>
  images.map((image) => ({
    id: image.id,
    label: image.prompt,
    thumbnail: image.thumbnail_url,
  }));

export const videoItems = (videos: VideoAsset[]) =>
  videos.map((video) => ({
    id: video.id,
    label: video.name,
    thumbnail: video.thumbnail_url,
    meta: `${video.duration.toFixed(1)}s`,
  }));

/** The newest image of each different prompt. */
export function recentPromptItems(images: ImageGeneration[]) {
  const seen = new Set<string>();
  return imageItems(images).filter((item) => {
    const prompt = item.label.trim();
    if (!prompt || seen.has(prompt)) return false;
    seen.add(prompt);
    return true;
  });
}

export type ModelState = "ready" | "missing" | "unavailable";

export function imageModelState(model: ImageModel): ModelState {
  if (!model.installed) return "missing";
  return model.available === false ? "unavailable" : "ready";
}

export const imageBackendName = {
  ollama: "Ollama",
  mlx: "MLX",
  diffusers: "Diffusers",
} as const;

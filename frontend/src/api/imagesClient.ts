export interface ImageOptions {
  width: number;
  height: number;
  steps: number;
  upscaler: "none" | "span" | "realesrgan";
}
export interface ImageModel {
  id: string;
  title: string;
  installed: boolean;
  img2img?: boolean;
  inpainting?: boolean;
  min_dimension: number;
  max_dimension: number;
  dimension_step: number;
  max_pixels: number;
  min_steps: number;
  max_steps: number;
  upscalers: ImageOptions["upscaler"][];
  defaults: ImageOptions;
}
export interface ImageGeneration {
  id: string;
  prompt: string;
  model: string;
  seed: number;
  parameters: ImageOptions & {
    mode?: "img2img" | "inpaint";
    strength?: number;
  };
  source_url?: string | null;
  mask_url?: string | null;
  width: number;
  height: number;
  elapsed_seconds: number;
  created_at: string;
  image_url: string;
  original_url: string;
  thumbnail_url: string;
}
export interface ImageConfig {
  models: ImageModel[];
  module_enabled: boolean;
}
export interface GenerationInput {
  prompt: string;
  model: string;
  seed: number | null;
  options: ImageOptions;
  source_image?: string;
  mask_image?: string;
  mask_generation_id?: string;
  source_generation_id?: string;
  source_variant?: "original" | "source";
  strength?: number;
}
export interface ImageEvent {
  event: string;
  message?: string;
  stage?: string;
  completed?: number;
  total?: number;
  generation?: ImageGeneration;
}
async function check(response: Response) {
  if (!response.ok) {
    const reason = await response.json().catch(() => null);
    throw new Error(
      typeof reason?.detail === "string"
        ? reason.detail
        : "Image request could not finish.",
    );
  }
  return response;
}
export async function readImageEvents(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: ImageEvent) => void,
): Promise<ImageGeneration> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: ImageGeneration | undefined;
  function consume(line: string) {
    if (!line.trim()) return;
    const event = JSON.parse(line) as ImageEvent;
    if (event.event === "error")
      throw new Error(event.message || "Image generation failed.");
    if (event.event === "completed" && event.generation)
      result = event.generation;
    onEvent(event);
  }
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      if (buffer.length > 2_000_000)
        throw new Error("Image progress response is too large.");
      let index: number;
      while ((index = buffer.indexOf("\n")) >= 0) {
        consume(buffer.slice(0, index));
        buffer = buffer.slice(index + 1);
      }
      if (done) break;
    }
    consume(buffer);
    if (!result)
      throw new Error("Image generation ended before a result was saved.");
    return result;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
export const imagesClient = {
  enhancePrompt: async (
    prompt: string,
    signal: AbortSignal,
  ): Promise<{ prompt: string; model: string }> =>
    (
      await check(
        await fetch("/api/images/enhance-prompt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt }),
          signal,
        }),
      )
    ).json(),
  config: async (signal?: AbortSignal): Promise<ImageConfig> =>
    (await check(await fetch("/api/images/config", { signal }))).json(),
  history: async (
    offset = 0,
    signal?: AbortSignal,
  ): Promise<{ items: ImageGeneration[]; more: boolean }> =>
    (
      await check(
        await fetch(`/api/images/generations?offset=${offset}`, { signal }),
      )
    ).json(),
  detail: async (id: string, signal?: AbortSignal): Promise<ImageGeneration> =>
    (
      await check(
        await fetch(`/api/images/generations/${encodeURIComponent(id)}`, {
          signal,
        }),
      )
    ).json(),
  generate: async (
    input: GenerationInput,
    onEvent: (event: ImageEvent) => void,
    signal: AbortSignal,
  ) => {
    const response = await check(
      await fetch("/api/images/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
        signal,
      }),
    );
    if (!response.body) throw new Error("Image progress is unavailable.");
    return readImageEvents(response.body, onEvent);
  },
};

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
  backend?: "ollama" | "mlx" | "diffusers";
  available?: boolean;
  unavailable_reason?: string | null;
  multi_reference?: boolean;
  max_references?: number;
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
    mode?: "img2img" | "inpaint" | "references";
    reference_count?: number;
    strength?: number;
  };
  reference_urls?: string[];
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
export interface ImageReference {
  image?: string;
  generation_id?: string;
  reference_index?: number;
}
export interface GenerationInput {
  references?: ImageReference[];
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
function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
const text = (value: unknown): value is string =>
  typeof value === "string" && value.length > 0;
const integer = (value: unknown): value is number =>
  typeof value === "number" && Number.isSafeInteger(value);
export function parseImageGeneration(value: unknown): ImageGeneration {
  if (
    !object(value) ||
    !text(value.id) ||
    !text(value.prompt) ||
    !text(value.model) ||
    !integer(value.seed) ||
    value.seed < 0 ||
    value.seed > 4294967295 ||
    !integer(value.width) ||
    value.width < 1 ||
    !integer(value.height) ||
    value.height < 1 ||
    typeof value.elapsed_seconds !== "number" ||
    !Number.isFinite(value.elapsed_seconds) ||
    value.elapsed_seconds < 0 ||
    !text(value.created_at) ||
    !Number.isFinite(Date.parse(value.created_at)) ||
    ![value.image_url, value.original_url, value.thumbnail_url].every(
      (v) => text(v) && v.startsWith("/api/images/generations/"),
    ) ||
    !object(value.parameters)
  )
    throw new Error("Invalid saved image response.");
  const p = value.parameters;
  if (
    ![p.width, p.height, p.steps].every((v) => integer(v) && v > 0) ||
    !["none", "span", "realesrgan"].includes(String(p.upscaler)) ||
    (p.mode !== undefined &&
      !["img2img", "inpaint", "references"].includes(String(p.mode))) ||
    (p.strength !== undefined &&
      (typeof p.strength !== "number" ||
        !Number.isFinite(p.strength) ||
        p.strength < 0.1 ||
        p.strength > 1)) ||
    (value.reference_urls !== undefined &&
      (!Array.isArray(value.reference_urls) ||
        value.reference_urls.length > 3 ||
        !value.reference_urls.every(
          (v) => text(v) && v.startsWith("/api/images/generations/"),
        ))) ||
    (p.mode === "references" &&
      (!integer(p.reference_count) ||
        p.reference_count < 1 ||
        p.reference_count > 3 ||
        !Array.isArray(value.reference_urls) ||
        value.reference_urls.length !== p.reference_count)) ||
    ![value.source_url, value.mask_url].every(
      (v) => v == null || (text(v) && v.startsWith("/api/images/generations/")),
    )
  )
    throw new Error("Invalid saved image settings.");
  return value as unknown as ImageGeneration;
}
function parseImageEvent(value: unknown): ImageEvent {
  if (!object(value)) throw new Error("Invalid image progress response.");
  if (value.event === "completed")
    return {
      event: "completed",
      generation: parseImageGeneration(value.generation),
    };
  if (value.event === "error" && text(value.message))
    return { event: "error", message: value.message };
  if (value.event === "status" && typeof value.message === "string")
    return { event: "status", message: value.message };
  if (
    value.event === "progress" &&
    integer(value.completed) &&
    integer(value.total) &&
    value.completed >= 0 &&
    value.total > 0 &&
    value.completed <= value.total &&
    (value.stage === undefined || typeof value.stage === "string")
  )
    return {
      event: "progress",
      completed: value.completed,
      total: value.total,
      stage: value.stage as string | undefined,
    };
  throw new Error("Invalid image progress response.");
}
export async function readImageEvents(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: ImageEvent) => void,
  signal?: AbortSignal,
): Promise<ImageGeneration> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: ImageGeneration | undefined;
  const abort = () => {
    void reader.cancel().catch(() => {});
  };
  signal?.addEventListener("abort", abort, { once: true });
  function consume(line: string) {
    signal?.throwIfAborted();
    if (!line.trim()) return;
    if (result) throw new Error("Unexpected event after the saved image.");
    const event = parseImageEvent(JSON.parse(line));
    if (event.event === "error")
      throw new Error(event.message || "Image generation failed.");
    if (event.event === "completed" && event.generation)
      result = event.generation;
    onEvent(event);
  }
  try {
    signal?.throwIfAborted();
    while (true) {
      const { value, done } = await reader.read();
      signal?.throwIfAborted();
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
    signal?.removeEventListener("abort", abort);
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
export const imagesClient = {
  delete: async (id: string): Promise<void> => {
    await check(
      await fetch(`/api/images/generations/${encodeURIComponent(id)}`, {
        method: "DELETE",
      }),
    );
  },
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
    )
      .json()
      .then((value) => {
        if (
          !object(value) ||
          !Array.isArray(value.items) ||
          typeof value.more !== "boolean"
        )
          throw new Error("Invalid image history response.");
        return {
          items: value.items.map(parseImageGeneration),
          more: value.more,
        };
      }),
  detail: async (id: string, signal?: AbortSignal): Promise<ImageGeneration> =>
    (
      await check(
        await fetch(`/api/images/generations/${encodeURIComponent(id)}`, {
          signal,
        }),
      )
    )
      .json()
      .then(parseImageGeneration),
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
    return readImageEvents(response.body, onEvent, signal);
  },
};

export async function prepareImageModel(
  model: string,
  signal: AbortSignal,
  onStatus: (message: string) => void,
) {
  const response = await check(
    await fetch("/api/images/prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model }),
      signal,
    }),
  );
  if (!response.body)
    throw new Error("Model preparation did not return progress.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "",
    completed = false;
  try {
    while (true) {
      signal.throwIfAborted();
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      if (buffer.length > 100000)
        throw new Error("Invalid preparation response.");
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.event === "error")
          throw new Error(event.message || "Could not prepare Klein.");
        if (event.event === "done") completed = true;
        if (event.event === "status" && typeof event.message === "string")
          onStatus(event.message);
      }
      if (done) break;
    }
    if (!completed)
      throw new Error("Model preparation ended before completion.");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export const outputFormats = [
  "png",
  "jpeg",
  "webp",
  "tiff",
  "wav",
  "mp3",
  "flac",
  "ogg",
  "mp4",
  "webm",
  "gif",
  "pdf",
] as const;
export type OutputFormat = (typeof outputFormats)[number];
export type MediaKind = "image" | "audio" | "video" | "animation" | "document";
export interface ConverterConfig {
  ready: boolean;
  max_upload_bytes: number;
  expires_seconds: number;
  formats: { id: OutputFormat; kind: MediaKind; available: boolean }[];
}
export const detailKinds = [
  "location",
  "device",
  "author",
  "date",
  "title",
  "software",
  "comment",
] as const;
/** Hidden information found in a file, such as the place of a photo. */
export interface MediaDetail {
  kind: (typeof detailKinds)[number];
  value: string;
}
export interface ConverterSource {
  id: string;
  name: string;
  size: number;
  kind: MediaKind;
  width: number;
  height: number;
  duration: number;
  audio: boolean;
  /** Only for PDF files. */
  pages?: number;
  details?: MediaDetail[];
  /** Only the first sound track, and no subtitles, are converted. */
  audio_tracks?: number;
  subtitle_tracks?: number;
}
export interface ConvertOptions {
  format: OutputFormat;
  quality: "small" | "balanced" | "high";
  max_edge: number;
  bitrate: number;
  fps: number;
  /** Resolution of images made from PDF pages. */
  dpi?: number;
  /** Seconds between the images taken from a video; 0 takes a single one. */
  frame_every?: number;
  gif_seconds: number;
  trim_start?: number;
  trim_end?: number | null;
  /** Largest acceptable result in MiB; replaces the quality setting. */
  target_mb?: number | null;
}
export const TARGET_MIN_MB = 0.05;
export const TARGET_MAX_MB = 200;
/** PDF files can be compressed to a size; pictures made from or into a PDF cannot. */
export const supportsTargetSize = (
  format: OutputFormat,
  source?: ConverterSource | null,
) =>
  source?.kind === "document"
    ? format === "pdf"
    : ["jpeg", "webp", "mp4", "webm"].includes(format);
const imageFormats: OutputFormat[] = ["png", "jpeg", "webp", "tiff"];
export const canTakeFrames = (
  format: OutputFormat,
  source?: ConverterSource | null,
) =>
  imageFormats.includes(format) &&
  (source?.kind === "video" || source?.kind === "animation");
/** Drop the target for files and formats that do not accept one. */
export const requestOptions = (
  options: ConvertOptions,
  source?: ConverterSource | null,
): ConvertOptions =>
  options.target_mb == null ||
  (supportsTargetSize(options.format, source) &&
    !(options.frame_every && canTakeFrames(options.format, source)))
    ? { ...options }
    : { ...options, target_mb: null };
export const targetSizeValid = (
  options: ConvertOptions,
  source?: ConverterSource | null,
) => {
  const { target_mb } = requestOptions(options, source);
  return (
    target_mb == null ||
    (Number.isFinite(target_mb) &&
      target_mb >= TARGET_MIN_MB &&
      target_mb <= TARGET_MAX_MB)
  );
};
export interface ConverterResult {
  format: OutputFormat;
  filename: string;
  size: number;
  source_size?: number;
  download_url: string;
}
/** Whole percent saved compared with the source, or null when nothing was saved. */
export function savedPercent(result: ConverterResult): number | null {
  if (!result.source_size) return null;
  const saved = Math.floor(100 * (1 - result.size / result.source_size));
  return saved > 0 ? saved : null;
}
export interface ConversionEvent {
  event: "status" | "progress";
  percent?: number | null;
}
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const kinds = ["image", "audio", "video", "animation", "document"];
const finite = (n: unknown): n is number =>
  typeof n === "number" && Number.isFinite(n) && n >= 0;
export function parseSource(value: unknown): ConverterSource {
  const v = value as ConverterSource;
  if (
    !v ||
    !uuid.test(v.id) ||
    typeof v.name !== "string" ||
    !finite(v.size) ||
    !kinds.includes(v.kind) ||
    !finite(v.width) ||
    !finite(v.height) ||
    !finite(v.duration) ||
    typeof v.audio !== "boolean" ||
    (v.kind === "document" && !(finite(v.pages) && v.pages >= 1)) ||
    (v.audio_tracks !== undefined && !finite(v.audio_tracks)) ||
    (v.subtitle_tracks !== undefined && !finite(v.subtitle_tracks)) ||
    (v.details !== undefined &&
      !(
        Array.isArray(v.details) &&
        v.details.every(
          (item) =>
            detailKinds.includes(item?.kind) && typeof item.value === "string",
        )
      ))
  )
    throw new Error("Invalid uploaded media response.");
  return v;
}
export function parseResult(value: unknown, id: string): ConverterResult {
  const v = value as ConverterResult;
  if (
    !v ||
    !uuid.test(id) ||
    !outputFormats.includes(v.format) ||
    typeof v.filename !== "string" ||
    !finite(v.size) ||
    (v.source_size !== undefined && !finite(v.source_size)) ||
    v.download_url !== `/api/studio/converter/${id}/download`
  )
    throw new Error("Invalid conversion result.");
  return v;
}
export function compatible(source: ConverterSource, kind: MediaKind): boolean {
  return kind === "audio"
    ? source.audio
    : kind === "image"
      ? source.kind !== "audio"
      : kind === "document"
        ? source.kind === "image" || source.kind === "document"
        : source.kind === "video" || source.kind === "animation";
}
async function checked(response: Response) {
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(
      typeof value?.detail === "string"
        ? value.detail
        : "Media conversion request failed.",
    );
  }
  return response;
}
export const converterClient = {
  async config(signal: AbortSignal): Promise<ConverterConfig> {
    const v = await (
      await checked(await fetch("/api/studio/converter/config", { signal }))
    ).json();
    if (
      typeof v?.ready !== "boolean" ||
      !finite(v.max_upload_bytes) ||
      !finite(v.expires_seconds) ||
      !Array.isArray(v.formats) ||
      !v.formats.every(
        (item: ConverterConfig["formats"][number]) =>
          item &&
          outputFormats.includes(item.id) &&
          kinds.includes(item.kind) &&
          typeof item.available === "boolean",
      )
    )
      throw new Error("Invalid converter configuration.");
    return v;
  },
  async upload(file: File, signal: AbortSignal) {
    const data = new FormData();
    data.set("file", file);
    return parseSource(
      await (
        await checked(
          await fetch("/api/studio/converter/upload", {
            method: "POST",
            body: data,
            signal,
          }),
        )
      ).json(),
    );
  },
  async convert(
    id: string,
    options: ConvertOptions,
    onEvent: (value: ConversionEvent) => void,
    signal: AbortSignal,
  ) {
    const response = await checked(
      await fetch(`/api/studio/converter/${encodeURIComponent(id)}/convert`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(options),
        signal,
      }),
    );
    if (!response.body) throw new Error("Conversion stream is unavailable.");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    let result: ConverterResult | undefined;
    const consume = (line: string) => {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.event === "error")
        throw new Error(
          typeof event.message === "string"
            ? event.message
            : "Conversion failed.",
        );
      if (event.event === "complete") result = parseResult(event.result, id);
      else if (event.event === "status") onEvent({ event: "status" });
      else if (
        event.event === "progress" &&
        (event.percent === null ||
          (finite(event.percent) && event.percent <= 100))
      )
        onEvent({ event: "progress", percent: event.percent });
      else throw new Error("Invalid conversion progress.");
    };
    try {
      while (true) {
        const { value, done } = await reader.read();
        pending += decoder.decode(value, { stream: !done });
        let index: number;
        while ((index = pending.indexOf("\n")) >= 0) {
          consume(pending.slice(0, index));
          pending = pending.slice(index + 1);
        }
        if (pending.length > 65536)
          throw new Error("Invalid conversion stream.");
        if (done) {
          consume(pending);
          break;
        }
      }
      signal.throwIfAborted();
      if (!result)
        throw new Error("Conversion ended before the file was ready.");
      return result;
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  },
  async archive(ids: string[], signal: AbortSignal) {
    if (
      !ids.length ||
      ids.length > 12 ||
      new Set(ids).size !== ids.length ||
      !ids.every((id) => uuid.test(id))
    )
      throw new Error("Invalid batch download selection.");
    const response = await checked(
      await fetch("/api/studio/converter/archive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids }),
        signal,
      }),
    );
    if (
      response.headers.get("content-type")?.split(";")[0] !== "application/zip"
    )
      throw new Error("Invalid batch download response.");
    return response.blob();
  },
  /** Put uploaded images into one PDF, in the given order. */
  async combine(ids: string[], signal: AbortSignal) {
    const response = await checked(
      await fetch("/api/studio/converter/combine", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids }),
        signal,
      }),
    );
    if (
      response.headers.get("content-type")?.split(";")[0] !== "application/pdf"
    )
      throw new Error("Invalid PDF response.");
    return response.blob();
  },
  async remove(id: string) {
    await checked(
      await fetch(`/api/studio/converter/${encodeURIComponent(id)}`, {
        method: "DELETE",
      }),
    );
  },
};

export type PreviewKind = "image" | "audio" | "video" | "pdf";
export function conversionPreviewKind(
  format: OutputFormat,
): PreviewKind | null {
  if (["png", "jpeg", "webp", "gif"].includes(format)) return "image";
  if (["wav", "mp3", "flac", "ogg"].includes(format)) return "audio";
  if (["mp4", "webm"].includes(format)) return "video";
  if (format === "pdf") return "pdf";
  return null;
}
/** A PDF is framed only when the browser also treats the chosen file as one. */
export const sourcePreviewKind = (
  source: ConverterSource,
  file: Pick<File, "type">,
): PreviewKind | null =>
  source.kind === "animation"
    ? "image"
    : source.kind !== "document"
      ? source.kind
      : file.type === "application/pdf"
        ? "pdf"
        : null;
const isZip = (result: ConverterResult) => result.filename.endsWith(".zip");
/** Several PDF pages are delivered as a ZIP, which cannot be previewed. */
export const resultPreviewKind = (result: ConverterResult) =>
  isZip(result) ? null : conversionPreviewKind(result.format);
export const resultLabel = (result: ConverterResult) =>
  result.format.toUpperCase() + (isZip(result) ? " · ZIP" : "");

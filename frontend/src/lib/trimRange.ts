import type {
  ConverterSource,
  ConvertOptions,
} from "../api/converterClient.ts";
export type TrimError = "invalid" | "outside" | "gif";
export function trimError(
  source: ConverterSource,
  options: ConvertOptions,
  enabled: boolean,
): TrimError | null {
  if (!enabled || source.kind === "image") return null;
  const start = options.trim_start ?? 0;
  const end = options.trim_end ?? null;
  if (
    !Number.isFinite(start) ||
    start < 0 ||
    start > 1800 ||
    (end !== null && (!Number.isFinite(end) || end <= start || end > 1800))
  )
    return "invalid";
  if (source.duration > 0 && start >= source.duration) return "outside";
  const effectiveEnd =
    source.duration > 0
      ? Math.min(end ?? source.duration, source.duration)
      : end;
  if (
    options.format === "gif" &&
    (end === null || (effectiveEnd !== null && effectiveEnd - start > 30))
  )
    return "gif";
  return null;
}
export function previewTrimRange(
  source: ConverterSource,
  options: ConvertOptions,
  enabled: boolean,
) {
  const error = trimError(source, options, enabled);
  if (
    !enabled ||
    source.kind === "image" ||
    (error !== null && error !== "gif")
  )
    return null;
  return {
    start: options.trim_start ?? 0,
    end:
      source.duration > 0
        ? Math.min(options.trim_end ?? source.duration, source.duration)
        : (options.trim_end ?? null),
  };
}

export type TrimEdge = "start" | "end";
/** One source of truth for pointer and keyboard edits on the two-ended timeline. */
export function moveTrimBoundary(
  edge: TrimEdge,
  time: number,
  start: number,
  end: number,
  duration: number,
) {
  if (![time, start, end, duration].every(Number.isFinite) || duration <= 0)
    return null;
  // Pointer coordinates are fractional pixels; keep edits at readable 10 ms precision.
  time =
    time <= 0 ? 0 : time >= duration ? duration : Math.round(time * 100) / 100;
  const gap = Math.min(0.01, duration);
  const low = Math.max(0, Math.min(start, duration - gap));
  const high = Math.max(low + gap, Math.min(end, duration));
  return edge === "start"
    ? { start: Math.max(0, Math.min(time, high - gap)), end: high }
    : { start: low, end: Math.min(duration, Math.max(time, low + gap)) };
}
export function trimBoundaryFrame(
  edge: TrimEdge,
  start: number,
  end: number,
  duration: number,
) {
  // An out point is exclusive. Seek just inside it, including at the file's end.
  return edge === "start"
    ? start
    : Math.max(start, Math.min(end, duration) - 0.001);
}

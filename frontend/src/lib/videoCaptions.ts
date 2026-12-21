import { subtitleError, type SubtitleCue } from "./subtitleCues.ts";
export interface CaptionStyle {
  font: "sans" | "serif" | "mono";
  size: number;
  color: string;
  position: "top" | "middle" | "bottom";
}
export interface VideoCaptions {
  mode: "soft" | "burn";
  cues: SubtitleCue[];
  style: CaptionStyle;
}
export const defaultCaptionStyle: CaptionStyle = {
  font: "sans",
  size: 32,
  color: "#ffffff",
  position: "bottom",
};
export function parseCaptionCues(
  value: unknown,
  duration: number,
): SubtitleCue[] {
  if (
    !Array.isArray(value) ||
    !value.length ||
    value.some(
      (c) =>
        !c ||
        typeof c.id !== "string" ||
        typeof c.text !== "string" ||
        typeof c.start !== "number" ||
        typeof c.end !== "number",
    ) ||
    subtitleError(value, duration)
  )
    throw new Error("Choose ordered subtitle cues that fit this video.");
  return value;
}
export function attachedCaptions(
  recipe: Record<string, unknown>,
  duration: number,
): VideoCaptions | null {
  const value = recipe.captions as VideoCaptions | undefined;
  try {
    if (value?.mode !== "soft") return null;
    return {
      mode: "soft",
      cues: parseCaptionCues(value.cues, duration),
      style: defaultCaptionStyle,
    };
  } catch {
    return null;
  }
}
export function captionRangeError(
  value: VideoCaptions | null | undefined,
  duration: number,
  start: number,
  end: number | null,
): boolean {
  if (!value) return false;
  try {
    parseCaptionCues(value.cues, duration);
  } catch {
    return true;
  }
  const stop = Math.min(end ?? duration, duration);
  return !value.cues.some((c) => c.end > start && c.start < stop);
}

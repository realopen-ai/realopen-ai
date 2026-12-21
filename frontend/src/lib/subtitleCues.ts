export interface SubtitleCue {
  id: string;
  start: number;
  end: number;
  text: string;
}

export function subtitleError(
  cues: SubtitleCue[],
  duration: number,
): "time" | "text" | "overlap" | "limit" | null {
  if (
    cues.length > 3000 ||
    cues.reduce((sum, cue) => sum + cue.text.length, 0) > 1000000
  )
    return "limit";
  let previous = 0;
  const ids = new Set<string>();
  for (const cue of cues) {
    if (
      !cue.id ||
      ids.has(cue.id) ||
      !Number.isFinite(cue.start) ||
      !Number.isFinite(cue.end) ||
      cue.start < 0 ||
      Math.round(cue.end * 1000) <= Math.round(cue.start * 1000) ||
      cue.end > Math.ceil(duration * 1000) / 1000
    )
      return "time";
    if (cue.start < previous) return "overlap";
    if (!cue.text.trim()) return "text";
    ids.add(cue.id);
    previous = cue.end;
  }
  return null;
}

export function activeSubtitle(
  cues: SubtitleCue[],
  seconds: number,
): SubtitleCue | undefined {
  return cues.find((cue) => cue.start <= seconds && seconds < cue.end);
}

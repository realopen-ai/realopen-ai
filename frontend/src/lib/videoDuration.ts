export const durationPresets = [2, 5, 10, 15] as const;
export function validVideoDuration(seconds: number, maximum = 30) {
  return Number.isSafeInteger(seconds) && seconds >= 1 && seconds <= maximum;
}
export function extensionMaximum(duration: number) {
  return Number.isFinite(duration) && duration > 0
    ? Math.max(0, Math.floor((720 - Math.round(duration * 24)) / 24))
    : 30;
}

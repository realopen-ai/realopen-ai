/** Native hosts return model metadata; local runtimes return explicit validity. */
export function canGenerateSpeech(status: unknown): boolean {
  if (!status || typeof status !== "object") return false;
  const value = status as Record<string, unknown>;
  if (value.enabled !== true) return false;
  const tts = value.tts;
  if (tts && typeof tts === "object" && "valid" in tts) {
    return (tts as { valid: unknown }).valid === true;
  }
  // `loaded: false` only means the healthy model has not been warmed up yet.
  return value.ready === true && tts !== false && tts != null;
}

export type ResponseVoiceState =
  | "inactive"
  | "connecting"
  | "listening"
  | "processing"
  | "speaking"
  | "interrupting"
  | "stopping"
  | "error";

/** Muting is a hard gate before both browser VAD and ASR transmission. */
export function shouldCaptureMicrophone(isMicMuted: boolean): boolean {
  return !isMicMuted;
}

/** Select the transport controlled by the shared right-edge stop button. */
export function responseTransportForStop(
  voiceState: ResponseVoiceState,
): "voice" | "text" {
  return voiceState === "processing" ||
    voiceState === "speaking" ||
    voiceState === "interrupting"
    ? "voice"
    : "text";
}

/** Speech must be this many times louder than the room to pause an answer. */
export const VAD_NOISE_MULTIPLIER = 5;

/** Room level after a sound turned out to be noise: only something clearly
 * louder may pause the answer again. */
export function noiseFloorAfter(floor: number, noise: number): number {
  return Math.max(floor, (noise * 1.2) / VAD_NOISE_MULTIPLIER);
}

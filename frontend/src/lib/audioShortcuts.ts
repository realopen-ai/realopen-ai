import type { AudioPlayback } from "./audioPlayback.ts";

type ShortcutEvent = Pick<
  KeyboardEvent,
  | "key"
  | "repeat"
  | "defaultPrevented"
  | "isComposing"
  | "ctrlKey"
  | "metaKey"
  | "altKey"
  | "preventDefault"
>;
export function handleAudioShortcut(
  event: ShortcutEvent,
  player: AudioPlayback,
  context: {
    enabled: boolean;
    typing: boolean;
    modalOpen: boolean;
    nativeSpace: boolean;
  },
): boolean {
  if (
    !context.enabled ||
    context.typing ||
    context.modalOpen ||
    event.defaultPrevented ||
    event.isComposing ||
    event.ctrlKey ||
    event.metaKey ||
    event.altKey ||
    player.snapshot().failed
  )
    return false;
  const space = event.key === " " || event.key === "Spacebar";
  const mute = event.key.toLowerCase() === "m";
  if (space && context.nativeSpace) return false; // Let focused buttons activate once.
  if (
    !space &&
    !mute &&
    !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)
  )
    return false;
  event.preventDefault();
  if ((space || mute) && event.repeat) return true;
  if (space) void player.toggle();
  else if (mute) player.mute();
  else if (event.key === "ArrowLeft") player.skip(-10);
  else if (event.key === "ArrowRight") player.skip(10);
  else {
    const state = player.snapshot();
    const volume = state.muted ? 0 : state.volume;
    player.setVolume(
      Math.round((volume + (event.key === "ArrowUp" ? 0.05 : -0.05)) * 100) /
        100,
    );
  }
  return true;
}

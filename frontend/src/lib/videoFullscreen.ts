/** Standard fullscreen plus the native video fallback used by mobile Safari. */
interface FullscreenContainer {
  requestFullscreen?: () => Promise<void>;
}
interface FullscreenVideo {
  webkitEnterFullscreen?: () => void;
}
interface FullscreenDocument {
  fullscreenEnabled?: boolean;
  fullscreenElement: unknown;
  exitFullscreen: () => Promise<void>;
}
export async function toggleVideoFullscreen(
  container: FullscreenContainer,
  video: FullscreenVideo,
  document: FullscreenDocument,
) {
  if (document.fullscreenElement === container) await document.exitFullscreen();
  else if (container.requestFullscreen && document.fullscreenEnabled !== false)
    await container.requestFullscreen();
  else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
  else throw new Error("Fullscreen is unavailable.");
}

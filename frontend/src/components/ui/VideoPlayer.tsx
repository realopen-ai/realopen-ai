import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
} from "react";
import { Maximize, Minimize } from "lucide-react";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { AudioPlayback } from "@/lib/audioPlayback";
import { toggleVideoFullscreen } from "@/lib/videoFullscreen";
import {
  PlaybackControls,
  PlayerTooltip,
  usePlaybackShortcuts,
} from "./AudioPlayer";
import { Button } from "./button";
import { useT } from "@/store/settingsStore";
import "./video-player.css";

type SafariVideo = HTMLVideoElement & { webkitEnterFullscreen?: () => void };
export function VideoPlayer({
  src,
  label,
  shortcutsEnabled = true,
  previewStart = 0,
  previewEnd = null,
  previewPosition,
  onTimeChange,
  overlay,
  filter,
}: {
  src: string;
  label: string;
  shortcutsEnabled?: boolean;
  previewStart?: number;
  previewEnd?: number | null;
  previewPosition?: { time: number };
  onTimeChange?: (seconds: number) => void;
  overlay?: (container: RefObject<HTMLDivElement | null>) => ReactNode;
  /** CSS filter for the picture only; captions and controls keep their colors. */
  filter?: string;
}) {
  const t = useT();
  const mediaSrc = mediaPreviewUrl(src, window.location.origin);
  const root = useRef<HTMLDivElement>(null);
  const media = useRef<SafariVideo>(null);
  const [player] = useState(() => new AudioPlayback());
  const state = useSyncExternalStore(player.subscribe, player.snapshot);
  const [fullscreen, setFullscreen] = useState(false);
  const [canFullscreen, setCanFullscreen] = useState(false);
  const [error, setError] = useState("");
  usePlaybackShortcuts(player, shortcutsEnabled, media);
  useEffect(() => {
    setError("");
    if (media.current) player.attach(media.current);
    const video = media.current;
    const stopOther = (event: Event) => {
      if ((event as CustomEvent).detail !== video) video?.pause();
    };
    window.addEventListener("realopen-audio-start", stopOther);
    return () => {
      window.removeEventListener("realopen-audio-start", stopOther);
      player.detach();
    };
  }, [player, src]);
  useEffect(() => {
    player.setRange(previewStart, previewEnd, previewPosition?.time);
  }, [player, src, previewStart, previewEnd, previewPosition]);
  useEffect(() => {
    const video = media.current;
    setCanFullscreen(
      !!(
        (document.fullscreenEnabled && root.current?.requestFullscreen) ||
        video?.webkitEnterFullscreen
      ),
    );
    const changed = () =>
      setFullscreen(document.fullscreenElement === root.current);
    const entered = () => setFullscreen(true);
    const exited = () => setFullscreen(false);
    document.addEventListener("fullscreenchange", changed);
    video?.addEventListener("webkitbeginfullscreen", entered);
    video?.addEventListener("webkitendfullscreen", exited);
    return () => {
      document.removeEventListener("fullscreenchange", changed);
      video?.removeEventListener("webkitbeginfullscreen", entered);
      video?.removeEventListener("webkitendfullscreen", exited);
    };
  }, []);
  async function toggleFullscreen() {
    if (!root.current || !media.current) return;
    setError("");
    try {
      await toggleVideoFullscreen(root.current, media.current, document);
    } catch {
      setError(t("studio.video.fullscreenError"));
    }
  }
  if (!mediaSrc)
    return (
      <p role="status" className="text-xs text-muted-foreground">
        {t("studio.video.error")}
      </p>
    );
  return (
    <div
      ref={root}
      data-controls-visible={!state.playing || state.waiting}
      className="studio-video-player group/video relative overflow-visible rounded-xl border border-border/70 bg-black"
      role="region"
      aria-label={label}
      aria-keyshortcuts={
        shortcutsEnabled
          ? "Space ArrowLeft ArrowRight ArrowUp ArrowDown M F"
          : undefined
      }
      onKeyDown={(event) => {
        if (
          !shortcutsEnabled ||
          !canFullscreen ||
          event.defaultPrevented ||
          event.repeat ||
          event.nativeEvent.isComposing ||
          event.ctrlKey ||
          event.metaKey ||
          event.altKey ||
          event.key.toLowerCase() !== "f"
        )
          return;
        if (
          (event.target as Element).closest(
            'input, select, textarea, [contenteditable]:not([contenteditable="false"])',
          )
        )
          return;
        event.preventDefault();
        void toggleFullscreen();
      }}
    >
      <video
        ref={media}
        onSeeked={(event) => onTimeChange?.(event.currentTarget.currentTime)}
        onPause={(event) => onTimeChange?.(event.currentTarget.currentTime)}
        onTimeUpdate={(event) =>
          onTimeChange?.(event.currentTarget.currentTime)
        }
        src={mediaSrc}
        style={{ filter }}
        aria-label={label}
        playsInline
        preload="metadata"
        tabIndex={0}
        className="studio-video-frame mx-auto max-h-[min(55dvh,520px)] w-full cursor-pointer rounded-xl bg-black object-contain focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={() => void player.toggle()}
        onPlay={(event) =>
          window.dispatchEvent(
            new CustomEvent("realopen-audio-start", {
              detail: event.currentTarget,
            }),
          )
        }
      />
      {overlay?.(root)}
      <div
        className={`studio-video-controls absolute inset-x-0 bottom-0 z-10 rounded-b-xl bg-gradient-to-t from-black/95 via-black/70 to-transparent px-2 pb-2 pt-10 transition-opacity duration-200 ${state.playing && !state.waiting ? "opacity-0 group-hover/video:opacity-100 group-focus-within/video:opacity-100" : "opacity-100"}`}
      >
        <PlaybackControls
          player={player}
          overlay
          shortcutsEnabled={shortcutsEnabled}
          seekLabel={t("studio.video.seek")}
          errorLabel={t("studio.video.error")}
          extraControls={
            canFullscreen ? (
              <PlayerTooltip
                label={t(
                  fullscreen
                    ? "studio.video.exitFullscreen"
                    : "studio.video.fullscreen",
                )}
                shortcut="F"
              >
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t(
                    fullscreen
                      ? "studio.video.exitFullscreen"
                      : "studio.video.fullscreen",
                  )}
                  aria-pressed={fullscreen}
                  onClick={() => void toggleFullscreen()}
                >
                  {fullscreen ? <Minimize /> : <Maximize />}
                </Button>
              </PlayerTooltip>
            ) : undefined
          }
        />
        {error && (
          <p role="status" className="mt-2 text-xs text-muted-foreground">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

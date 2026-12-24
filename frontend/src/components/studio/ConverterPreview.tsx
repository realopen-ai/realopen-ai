import { useEffect, useRef, useState } from "react";
import { File } from "lucide-react";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { VideoPlayer } from "@/components/ui/VideoPlayer";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import type { PreviewKind } from "@/api/converterClient";
import { useT } from "@/store/settingsStore";

/** Inline media is optional: downloads remain usable when a browser lacks a codec. */
export function ConverterPreview({
  src,
  kind,
  label,
  active,
  shortcutsEnabled,
  onFocus,
  previewStart = 0,
  previewEnd = null,
  previewPosition,
}: {
  src: string;
  kind: PreviewKind | null;
  label: string;
  active: boolean;
  shortcutsEnabled: boolean;
  onFocus: () => void;
  previewStart?: number;
  previewEnd?: number | null;
  previewPosition?: { time: number };
}) {
  const t = useT();
  const mediaSrc = mediaPreviewUrl(src, window.location.origin);
  const container = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
  }, [src, kind]);
  useEffect(() => {
    const elements = container.current?.querySelectorAll("audio, video");
    const stop = (event?: Event) => {
      elements?.forEach((element) => {
        if (!event || (event as CustomEvent).detail !== element)
          (element as HTMLMediaElement).pause();
      });
    };
    window.addEventListener("realopen-audio-start", stop);
    return () => {
      window.removeEventListener("realopen-audio-start", stop);
      stop();
    };
  }, [src, kind, failed]);
  useEffect(() => {
    if (!active)
      container.current
        ?.querySelectorAll("audio, video")
        .forEach((element) => (element as HTMLMediaElement).pause());
  }, [active]);
  return (
    <div
      ref={container}
      className="w-full min-w-0"
      onPointerDown={onFocus}
      onFocusCapture={onFocus}
      onPlayCapture={onFocus}
      onErrorCapture={() => setFailed(true)}
    >
      {!kind || failed || !mediaSrc ? (
        <div className="flex min-h-40 flex-col items-center justify-center gap-3 rounded-xl border border-border/60 bg-background/40 p-5">
          <File className="size-8 text-muted-foreground" />
          <p role="status" className="max-w-sm text-xs text-muted-foreground">
            {t("studio.convert.previewUnavailable")}
          </p>
        </div>
      ) : kind === "pdf" ? (
        <iframe
          src={mediaSrc}
          title={label}
          className="h-[min(60dvh,560px)] w-full rounded-xl border border-border/60 bg-white"
        />
      ) : kind === "image" ? (
        <div className="overflow-hidden rounded-xl border border-border/60 bg-[conic-gradient(var(--color-secondary)_25%,transparent_0_50%,var(--color-secondary)_0_75%,transparent_0)] bg-size-[16px_16px]">
          <img
            src={mediaSrc}
            alt={label}
            className="mx-auto max-h-[min(55dvh,520px)] w-full object-contain"
          />
        </div>
      ) : kind === "audio" ? (
        <AudioPlayer
          src={mediaSrc}
          previewStart={previewStart}
          previewEnd={previewEnd}
          previewPosition={previewPosition}
          label={label}
          shortcutsEnabled={shortcutsEnabled}
          analyzeWaveform={false}
        />
      ) : (
        <VideoPlayer
          src={mediaSrc}
          previewStart={previewStart}
          previewEnd={previewEnd}
          previewPosition={previewPosition}
          label={label}
          shortcutsEnabled={shortcutsEnabled}
        />
      )}
    </div>
  );
}

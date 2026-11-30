import { useEffect, useRef, useState } from "react";
import { File } from "lucide-react";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import { useT } from "@/store/settingsStore";

/** Inline media is optional: downloads remain usable when a browser lacks a codec. */
export function ConverterPreview({
  src,
  kind,
  label,
  active,
  shortcutsEnabled,
  onFocus,
}: {
  src: string;
  kind: "image" | "audio" | "video" | null;
  label: string;
  active: boolean;
  shortcutsEnabled: boolean;
  onFocus: () => void;
}) {
  const t = useT();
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
      {!kind || failed ? (
        <div className="flex min-h-40 flex-col items-center justify-center gap-3 rounded-xl border border-border/60 bg-background/40 p-5">
          <File className="size-8 text-muted-foreground" />
          <p role="status" className="max-w-sm text-xs text-muted-foreground">
            {t("studio.convert.previewUnavailable")}
          </p>
        </div>
      ) : kind === "image" ? (
        <div className="overflow-hidden rounded-xl border border-border/60 bg-[conic-gradient(var(--color-secondary)_25%,transparent_0_50%,var(--color-secondary)_0_75%,transparent_0)] bg-size-[16px_16px]">
          <img
            src={src}
            alt={label}
            className="mx-auto max-h-[min(55dvh,520px)] w-full object-contain"
          />
        </div>
      ) : kind === "audio" ? (
        <AudioPlayer
          src={src}
          label={label}
          shortcutsEnabled={shortcutsEnabled}
          analyzeWaveform={false}
        />
      ) : (
        <video
          src={src}
          aria-label={label}
          controls
          playsInline
          preload="metadata"
          className="mx-auto max-h-[min(55dvh,520px)] w-full rounded-xl bg-black"
          onPlay={(event) =>
            window.dispatchEvent(
              new CustomEvent("realopen-audio-start", {
                detail: event.currentTarget,
              }),
            )
          }
        />
      )}
    </div>
  );
}

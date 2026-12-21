import { useEffect, useRef, useState } from "react";
import { AudioLines, Film, Loader2 } from "lucide-react";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { useT } from "@/store/settingsStore";

/** Decode a few frames sequentially; drawing to canvas avoids extra image URLs. */
export function TrimFilmstrip({
  src,
  duration,
  video,
  active,
}: {
  src?: string;
  duration: number;
  video: boolean;
  active: boolean;
}) {
  const t = useT();
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  const [status, setStatus] = useState<"loading" | "ready" | "unavailable">(
    "loading",
  );
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const measure = () =>
      setWidth(Math.round(element.getBoundingClientRect().width));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const url = src ? mediaPreviewUrl(src, window.location.origin) : undefined;
    if (!active || !video || !url || duration <= 0 || !width) return;
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    const request = new AbortController();
    const media = document.createElement("video");
    media.muted = true;
    media.playsInline = true;
    media.preload = "auto";
    setStatus("loading");
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    element.width = Math.round(width * ratio);
    element.height = Math.round(56 * ratio);
    context.scale(ratio, ratio);
    context.clearRect(0, 0, width, 56);
    function wait(event: "loadeddata" | "seeked") {
      return new Promise<void>((resolve, reject) => {
        const finish = (error?: unknown) => {
          clearTimeout(timeout);
          media.removeEventListener(event, ready);
          media.removeEventListener("error", failed);
          request.signal.removeEventListener("abort", aborted);
          if (error) reject(error);
          else resolve();
        };
        const ready = () => finish();
        const failed = () => finish(new Error("Video frame unavailable"));
        const aborted = () => finish(new DOMException("Aborted", "AbortError"));
        const timeout = setTimeout(failed, 8000);
        media.addEventListener(event, ready, { once: true });
        media.addEventListener("error", failed, { once: true });
        request.signal.addEventListener("abort", aborted, { once: true });
        if (request.signal.aborted) aborted();
      });
    }
    async function draw() {
      const loaded = wait("loadeddata");
      media.src = url!;
      await loaded;
      const count = Math.max(4, Math.min(12, Math.ceil(width / 64)));
      const cell = width / count;
      for (let index = 0; index < count; index++) {
        if (request.signal.aborted) return;
        const time = Math.max(
          0,
          Math.min((duration * index) / (count - 1), duration - 0.04),
        );
        if (Math.abs(media.currentTime - time) > 0.001) {
          const sought = wait("seeked");
          media.currentTime = time;
          await sought;
        }
        if (request.signal.aborted) return;
        const frameRatio = media.videoWidth / media.videoHeight;
        const cellRatio = cell / 56;
        const cropWidth =
          frameRatio > cellRatio
            ? media.videoHeight * cellRatio
            : media.videoWidth;
        const cropHeight =
          frameRatio > cellRatio
            ? media.videoHeight
            : media.videoWidth / cellRatio;
        context!.drawImage(
          media,
          (media.videoWidth - cropWidth) / 2,
          (media.videoHeight - cropHeight) / 2,
          cropWidth,
          cropHeight,
          index * cell,
          0,
          cell + 1,
          56,
        );
      }
      if (!request.signal.aborted) setStatus("ready");
    }
    void draw().catch(() => {
      if (!request.signal.aborted) setStatus("unavailable");
    });
    return () => {
      request.abort();
      media.pause();
      media.removeAttribute("src");
      media.load();
    };
  }, [src, duration, video, active, width]);
  return (
    <div
      className="pointer-events-none absolute inset-0 overflow-hidden rounded-lg bg-secondary/70"
      aria-hidden="true"
    >
      <canvas
        ref={canvas}
        className={`h-full w-full ${video && status === "ready" ? "opacity-100" : "opacity-0"}`}
      />
      {(!video || status !== "ready") && (
        <div className="absolute inset-0 flex items-center justify-center gap-2 text-muted-foreground">
          {!video ? (
            <AudioLines className="size-5 opacity-60" />
          ) : status === "loading" ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <>
              <Film className="size-4" />
              <span className="text-[10px]">
                {t("studio.trim.framesUnavailable")}
              </span>
            </>
          )}
        </div>
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
import { audioClient, type AudioClip } from "@/api/audioClient";
import { imagesClient, type ImageGeneration } from "@/api/imagesClient";
import { videoClient, type VideoAsset } from "@/api/videoClient";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useT } from "@/store/settingsStore";

export function StudioLibrary({
  open,
  onOpenChange,
  onImage,
  onAudio,
  onVideo,
  onAnimate,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onImage: (image: ImageGeneration) => void;
  onAudio: (clip: AudioClip) => void;
  onVideo: (clip: VideoAsset) => void;
  onAnimate: (image: ImageGeneration) => void;
}) {
  const t = useT();
  const [filter, setFilter] = useState<"all" | "image" | "audio" | "video">(
    "all",
  );
  const [videos, setVideos] = useState<VideoAsset[]>([]);
  const [moreVideos, setMoreVideos] = useState(false);
  const [images, setImages] = useState<ImageGeneration[]>([]);
  const [audio, setAudio] = useState<AudioClip[]>([]);
  const [moreImages, setMoreImages] = useState(false);
  const [moreAudio, setMoreAudio] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [page, setPage] = useState(0);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void Promise.allSettled([
      imagesClient.history(page * 24, controller.signal),
      audioClient.history(page * 30, controller.signal),
      videoClient.history(page * 24, controller.signal),
    ]).then(([imageResult, audioResult, videoResult]) => {
      if (controller.signal.aborted) return;
      if (imageResult.status === "fulfilled") {
        const value = imageResult.value;
        setImages((prev) =>
          page
            ? [
                ...prev,
                ...value.items.filter(
                  (item) => !prev.some((old) => old.id === item.id),
                ),
              ]
            : value.items,
        );
        setMoreImages(value.more);
      }
      if (audioResult.status === "fulfilled") {
        const value = audioResult.value;
        setAudio((prev) =>
          page
            ? [
                ...prev,
                ...value.items.filter(
                  (item) => !prev.some((old) => old.id === item.id),
                ),
              ]
            : value.items,
        );
        setMoreAudio(value.more);
      }
      if (videoResult.status === "fulfilled") {
        const value = videoResult.value;
        setVideos((prev) =>
          page
            ? [
                ...prev,
                ...value.items.filter(
                  (item) => !prev.some((old) => old.id === item.id),
                ),
              ]
            : value.items,
        );
        setMoreVideos(value.more);
      }
      if (
        videoResult.status === "rejected" ||
        imageResult.status === "rejected" ||
        audioResult.status === "rejected"
      )
        setError(t("studio.libraryError"));
      setLoading(false);
    });
    return () => controller.abort();
  }, [open, page, retry]);
  const entries = [
    ...(filter === "all" || filter === "image"
      ? images.map((value) => ({ kind: "image" as const, value }))
      : []),
    ...(filter === "all" || filter === "audio"
      ? audio.map((value) => ({ kind: "audio" as const, value }))
      : []),
    ...(filter === "all" || filter === "video"
      ? videos.map((value) => ({ kind: "video" as const, value }))
      : []),
  ].sort((a, b) => b.value.created_at.localeCompare(a.value.created_at));
  return (
    <Sheet
      open={open}
      onOpenChange={(value) => {
        if (!value) setPage(0);
        onOpenChange(value);
      }}
    >
      <SheetContent
        aria-describedby={undefined}
        className="flex w-full flex-col overflow-y-auto sm:w-[720px] sm:max-w-[90vw]"
      >
        <SheetTitle>{t("studio.library")}</SheetTitle>
        <div className="mt-4 flex gap-1">
          {(["all", "image", "audio", "video"] as const).map((value) => (
            <Button
              key={value}
              size="sm"
              variant={filter === value ? "secondary" : "ghost"}
              aria-pressed={filter === value}
              onClick={() => setFilter(value)}
            >
              {t(`studio.${value}`)}
            </Button>
          ))}
        </div>
        {error && (
          <div role="alert" className="my-2 text-sm text-danger">
            {error}
            <Button
              variant="ghost"
              size="xs"
              onClick={() => setRetry((value) => value + 1)}
            >
              {t("studio.refresh")}
            </Button>
          </div>
        )}
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
          {entries.map((entry) => (
            <div
              key={`${entry.kind}-${entry.value.id}`}
              className="min-w-0 space-y-1"
            >
              <button
                type="button"
                className="min-w-0 overflow-hidden rounded-xl border border-border bg-background text-start hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => {
                  if (entry.kind === "image") onImage(entry.value);
                  else if (entry.kind === "video") onVideo(entry.value);
                  else onAudio(entry.value);
                  onOpenChange(false);
                }}
              >
                {entry.kind !== "audio" ? (
                  <img
                    src={entry.value.thumbnail_url}
                    alt=""
                    loading="lazy"
                    className="aspect-square w-full object-cover"
                  />
                ) : (
                  <div className="flex aspect-square flex-col items-center justify-center gap-2 bg-primary/5 p-3">
                    <span className="text-2xl">♫</span>
                    <span className="text-xs text-muted-foreground">
                      {entry.value.duration.toFixed(1)}s · WAV
                    </span>
                  </div>
                )}
                <p
                  dir="auto"
                  className="align-interface line-clamp-2 p-2 text-xs"
                >
                  {entry.kind === "image"
                    ? entry.value.prompt
                    : entry.kind === "video"
                      ? entry.value.name
                      : entry.value.text}
                </p>
              </button>
              {entry.kind === "image" && (
                <Button
                  size="xs"
                  variant="ghost"
                  className="w-full"
                  onClick={() => {
                    onAnimate(entry.value);
                    onOpenChange(false);
                  }}
                >
                  {t("studio.video.animate")}
                </Button>
              )}
            </div>
          ))}
        </div>
        {!loading && !entries.length && (
          <p className="py-12 text-center text-sm text-muted-foreground">
            {t("studio.libraryEmpty")}
          </p>
        )}
        {loading && (
          <p role="status" className="p-4 text-sm text-muted-foreground">
            {t("studio.loading")}
          </p>
        )}
        {(moreImages || moreAudio || moreVideos) && (
          <Button
            variant="outline"
            disabled={loading}
            onClick={() => setPage((value) => value + 1)}
          >
            {t("lens.loadMore")}
          </Button>
        )}
      </SheetContent>
    </Sheet>
  );
}

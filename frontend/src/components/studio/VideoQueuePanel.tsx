import { useSyncExternalStore, useState } from "react";
import { videoQueue, videoPending } from "@/lib/videoQueue";
import { videoClient, type VideoAsset } from "@/api/videoClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
export function VideoQueuePanel({
  onOpen,
}: {
  onOpen?: (asset: VideoAsset) => void;
}) {
  const t = useT();
  const jobs = useSyncExternalStore(videoQueue.subscribe, videoQueue.snapshot);
  const [error, setError] = useState("");
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">{t("studio.video")}</h3>
      {(error || videoQueue.error()) && (
        <p role="alert" className="text-xs text-danger">
          {error || videoQueue.error()}
        </p>
      )}
      {!jobs.length && (
        <p className="text-xs text-muted-foreground">
          {t("studio.video.queueEmpty")}
        </p>
      )}
      {jobs.map((job) => (
        <div
          key={job.id}
          className="rounded-lg border border-border/70 p-3 text-xs"
        >
          <p className="mb-1 font-medium">
            {job.operation === "continue"
              ? t("studio.video.extend")
              : job.operation === "generate"
                ? t("studio.video.generate")
                : t("studio.video.export")}
          </p>
          <p
            role="status"
            className={
              job.state === "failed" ? "text-danger" : "text-muted-foreground"
            }
          >
            {job.message}
          </p>
          {videoPending(job) && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => {
                void videoClient
                  .cancel(job.id)
                  .then(() => videoQueue.refresh())
                  .catch((e) => setError(e.message));
              }}
            >
              {t("common.cancel")}
            </Button>
          )}
          {job.result && onOpen && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => onOpen(job.result!)}
            >
              {t("studio.video.open")}
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}

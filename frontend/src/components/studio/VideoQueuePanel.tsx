import { errorText } from "@/lib/errorText";
import { useSyncExternalStore, useState } from "react";
import { videoQueue, videoPending } from "@/lib/videoQueue";
import { jobText } from "@/lib/jobText";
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
          {error || errorText(videoQueue.error())}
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
          {typeof job.parameters.prompt === "string" && (
            <p
              dir="auto"
              className="align-interface mb-1 truncate text-[11px] text-muted-foreground"
              title={job.parameters.prompt}
            >
              {job.parameters.prompt}
            </p>
          )}
          <p
            role="status"
            className={
              job.state === "failed" ? "text-danger" : "text-muted-foreground"
            }
          >
            {jobText(job.message)}
          </p>
          {videoPending(job) && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => {
                void videoClient
                  .cancel(job.id)
                  .then(() => videoQueue.refresh())
                  .catch((e) => setError(errorText(e)));
              }}
            >
              {t("common.cancel")}
            </Button>
          )}
          {job.can_resume && ["failed", "cancelled"].includes(job.state) && (
            <Button
              size="xs"
              variant="outline"
              onClick={() => {
                void videoClient
                  .retry(job.id)
                  .then(() => videoQueue.refresh())
                  .catch((e) => setError(errorText(e)));
              }}
            >
              {t("studio.video.resume")}
            </Button>
          )}
          {videoPending(job) && typeof job.percent === "number" && (
            <div
              className="mt-2 h-1 overflow-hidden rounded-full bg-secondary"
              role="progressbar"
              aria-label={t("studio.video.progress")}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.max(0, Math.min(100, job.percent))}
            >
              <div
                className="h-full bg-foreground/70 transition-[width]"
                style={{ width: `${Math.max(0, Math.min(100, job.percent))}%` }}
              />
            </div>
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

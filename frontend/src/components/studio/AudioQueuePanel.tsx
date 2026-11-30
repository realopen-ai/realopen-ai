import { useSyncExternalStore } from "react";
import { audioQueue } from "@/lib/audioQueue";
import type { AudioClip } from "@/api/audioClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
export function AudioQueuePanel({
  onChoose,
}: {
  onChoose: (clip: AudioClip) => void;
}) {
  const t = useT();
  const jobs = useSyncExternalStore(audioQueue.subscribe, audioQueue.snapshot);
  if (!jobs.length) return null;
  return (
    <section className="rounded-2xl border border-border p-3">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{t("studio.audio")}</h3>
        <Button
          variant="ghost"
          size="xs"
          disabled={jobs.every((job) =>
            ["waiting", "running", "cancelling"].includes(job.state),
          )}
          onClick={() => audioQueue.clearFinished()}
        >
          {t("images.clearFinished")}
        </Button>
      </div>
      <ol className="space-y-2">
        {jobs.map((job) => (
          <li key={job.id} className="rounded-xl border border-border p-3">
            <p className="line-clamp-2 text-xs">{job.input.text}</p>
            <p role="status" className="my-2 text-xs text-muted-foreground">
              {t(`images.job.${job.state}`)}
            </p>
            {job.state === "failed" && (
              <p role="alert" className="my-2 text-xs text-danger">
                {job.error}
              </p>
            )}
            {job.result && (
              <Button
                variant="outline"
                size="xs"
                onClick={() => onChoose(job.result!)}
              >
                {t("studio.openAudio")}
              </Button>
            )}
            {["waiting", "running", "cancelling"].includes(job.state) && (
              <Button
                variant="outline"
                size="xs"
                disabled={job.state === "cancelling"}
                onClick={() => audioQueue.cancel(job.id)}
              >
                {t("images.cancel")}
              </Button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

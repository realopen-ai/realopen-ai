import { errorText } from "@/lib/errorText";
import { useState, useSyncExternalStore } from "react";
import {
  transcriptionQueue,
  transcriptPending,
} from "@/lib/transcriptionQueue";
import { jobText } from "@/lib/jobText";
import { transcriptionClient } from "@/api/transcriptionClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
export function TranscriptionQueuePanel({
  onOpen,
}: {
  onOpen: (id: string) => void;
}) {
  const t = useT();
  const jobs = useSyncExternalStore(
    transcriptionQueue.subscribe,
    transcriptionQueue.snapshot,
  );
  const [error, setError] = useState("");
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium">{t("transcribe.title")}</h3>
      {(error || transcriptionQueue.error()) && (
        <p role="alert" className="text-xs text-danger">
          {error || errorText(transcriptionQueue.error())}
        </p>
      )}
      {jobs.map((job) => (
        <div
          key={job.id}
          className="space-y-2 rounded-lg border border-border p-3 text-xs"
        >
          <p dir="auto" className="align-interface truncate" title={job.name}>
            {job.name}
          </p>
          <p
            role="status"
            className={
              job.state === "failed" ? "text-danger" : "text-muted-foreground"
            }
          >
            {jobText(job.message)}
          </p>
          <Button size="xs" variant="ghost" onClick={() => onOpen(job.id)}>
            {t("transcribe.open")}
          </Button>
          {transcriptPending(job) && (
            <Button
              size="xs"
              variant="ghost"
              disabled={job.state === "cancelling"}
              onClick={() =>
                void transcriptionClient
                  .cancel(job.id)
                  .then(() => transcriptionQueue.refresh())
                  .catch((e) => setError(errorText(e)))
              }
            >
              {t("common.cancel")}
            </Button>
          )}
        </div>
      ))}
    </section>
  );
}

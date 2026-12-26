import { errorText } from "@/lib/errorText";
import { useEffect, useState, useSyncExternalStore } from "react";
import { Headphones, Loader2, RotateCcw } from "lucide-react";
import {
  audioQueue,
  AUDIO_QUEUE_LIMIT,
  isAudioPending,
} from "@/lib/audioQueue";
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
  const [now, setNow] = useState(Date.now);
  const running = jobs.some(
    (job) => job.state === "running" || job.state === "cancelling",
  );
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  const pending = jobs.filter(isAudioPending).length;
  if (!jobs.length) return null;
  return (
    <section
      aria-label={t("studio.audioQueue")}
      className="rounded-2xl border border-border/70 bg-card p-3.5"
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-medium">
          <Headphones className="size-4 text-muted-foreground" />
          {t("studio.audioQueue")} · {pending}
        </h3>
        <Button
          variant="ghost"
          size="xs"
          disabled={jobs.every(isAudioPending)}
          onClick={() => audioQueue.clearFinished()}
        >
          {t("images.clearFinished")}
        </Button>
      </div>
      <p className="mb-3 text-[11px] text-muted-foreground">
        {t("studio.audioQueueHint")}
      </p>
      <ol className="max-h-80 space-y-2 overflow-y-auto">
        {jobs.map((job) => (
          <li key={job.id} className="rounded-xl border border-border/60 p-3">
            <p dir="auto" className="align-interface line-clamp-2 text-xs">
              {job.input.text}
            </p>
            <p className="mt-1 text-[11px] text-muted-foreground">
              {job.voiceName.startsWith("custom:")
                ? t("settings.voice.customVoice")
                : job.voiceName}
            </p>
            <div className="my-2 flex items-center gap-2 text-xs text-muted-foreground">
              {(job.state === "running" || job.state === "cancelling") && (
                <Loader2 aria-hidden className="size-3 animate-spin" />
              )}
              <span role="status">
                {t(`images.job.${job.state}`)}
                {job.state === "waiting" &&
                  ` · ${t("studio.queuePosition", { position: jobs.filter(isAudioPending).findIndex((value) => value.id === job.id) + 1 })}`}
              </span>
              {job.started && (
                <span className="ms-auto tabular-nums">
                  {Math.max(
                    0,
                    Math.floor(((job.finished ?? now) - job.started) / 1000),
                  )}
                  s
                </span>
              )}
            </div>
            {job.state === "failed" && (
              <p role="alert" className="my-2 break-words text-xs text-danger">
                {errorText(job.error)}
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
            {isAudioPending(job) && (
              <Button
                variant="outline"
                size="xs"
                disabled={job.state === "cancelling"}
                onClick={() => audioQueue.cancel(job.id)}
              >
                {t("images.cancel")}
              </Button>
            )}
            {(job.state === "failed" || job.state === "cancelled") && (
              <Button
                variant="outline"
                size="xs"
                disabled={pending >= AUDIO_QUEUE_LIMIT}
                onClick={() => audioQueue.retry(job.id)}
              >
                <RotateCcw className="size-3" />
                {t("studio.retryAudio")}
              </Button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

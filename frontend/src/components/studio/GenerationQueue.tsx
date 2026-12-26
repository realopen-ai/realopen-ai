import { useState } from "react";
import { type ImageGeneration } from "@/api/imagesClient";
import {
  type ImageJob,
  isPending,
  QUEUE_LIMIT,
  studioQueue,
} from "@/lib/imageQueue";
import { jobText } from "@/lib/jobText";
import { useImageViewerStore } from "@/store/imageViewerStore";
import { useT } from "@/store/settingsStore";
import { Button } from "@/components/ui/button";

export function GenerationQueue({
  jobs,
  onChoose,
  onReuse,
  onRetry,
}: {
  jobs: ImageJob[];
  onChoose: (value: ImageGeneration) => void;
  onReuse: (value: ImageGeneration) => void;
  onRetry: (id: string) => void;
}) {
  const t = useT();
  const openViewer = useImageViewerStore((s) => s.open);
  const [comparison, setComparison] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  if (!jobs.length) return null;
  const results = jobs.flatMap((job) =>
    job.result && comparison.includes(job.id) ? [job.result] : [],
  );
  return (
    <section
      aria-label={t("images.queue")}
      className="rounded-2xl border border-border/70 bg-card p-3.5"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-medium">
          {t("images.queue")} · {jobs.filter(isPending).length}
        </h2>
        <Button
          type="button"
          variant="ghost"
          size="xs"
          disabled={results.length < 2}
          aria-pressed={comparing}
          onClick={() => setComparing((value) => !value)}
        >
          {t("images.compareSelected")}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="xs"
          className="ms-auto"
          disabled={jobs.every(isPending)}
          onClick={() => {
            studioQueue.clearFinished();
            setComparison([]);
          }}
        >
          {t("images.clearFinished")}
        </Button>
      </div>
      <p className="mt-1 text-[11px] text-muted-foreground">
        {t("images.queueHint")}
      </p>
      {comparing && results.length >= 2 && (
        <div className="mt-3 grid grid-cols-2 gap-2">
          {results.map((value, index) => (
            <div
              key={value.id}
              className="min-w-0 rounded-xl border border-border/60 p-2"
            >
              <button
                type="button"
                aria-label={value.prompt}
                className="block w-full focus-visible:ring-2 focus-visible:ring-ring"
                onClick={(event) =>
                  openViewer(
                    results.map((image) => ({
                      src: image.image_url,
                      originalSrc: image.original_url,
                      filename: `image-${image.id}.png`,
                    })),
                    index,
                    event.currentTarget,
                  )
                }
              >
                <img
                  loading="lazy"
                  src={value.image_url}
                  alt={value.prompt}
                  className="aspect-square w-full rounded-lg object-contain"
                />
              </button>
              <p
                dir="auto"
                className="align-interface mt-2 line-clamp-2 text-xs"
              >
                {value.prompt}
              </p>
              <p className="mt-1 text-[11px] text-muted-foreground">
                {t("images.seed")}: {value.seed}
              </p>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={() => onReuse(value)}
              >
                {t("images.reuseSettings")}
              </Button>
            </div>
          ))}
        </div>
      )}
      <ol className="mt-3 max-h-80 space-y-2 overflow-y-auto">
        {jobs.map((job) => (
          <li
            key={job.id}
            className="flex items-start gap-3 rounded-xl border border-border/60 p-2.5"
          >
            {job.result && (
              <button
                type="button"
                onClick={() => onChoose(job.result!)}
                aria-label={job.prompt}
                className="shrink-0 rounded-lg focus-visible:ring-2 focus-visible:ring-ring"
              >
                <img
                  src={job.result.thumbnail_url}
                  alt=""
                  className="size-16 rounded-lg object-cover"
                />
              </button>
            )}
            <div className="min-w-0 flex-1">
              <p dir="auto" className="align-interface line-clamp-2 text-xs">
                {job.prompt}
              </p>
              <p
                className="mt-1 text-[11px] text-muted-foreground"
                role="status"
              >
                {t(`images.job.${job.state}`)}
                {job.state === "running" && job.total > 0
                  ? ` · ${job.done}/${job.total}`
                  : ""}
              </p>
              {job.state === "running" && job.message && (
                <p className="mt-1 break-words text-[11px] text-muted-foreground">
                  {jobText(job.message)}
                </p>
              )}
              {job.state === "failed" && (
                <p
                  role="alert"
                  className="mt-1 break-words text-xs text-danger"
                >
                  {jobText(job.message)}
                </p>
              )}
              {job.state === "running" && job.total > 0 && (
                <progress
                  aria-label={t("images.queueProgress")}
                  className="mt-1 h-1 w-full"
                  value={job.done}
                  max={job.total}
                />
              )}
              {job.result && (
                <div className="mt-1 flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-1 text-[11px]">
                    <input
                      type="checkbox"
                      checked={comparison.includes(job.id)}
                      disabled={
                        !comparison.includes(job.id) && comparison.length >= 4
                      }
                      onChange={(event) =>
                        setComparison((prev) =>
                          event.target.checked
                            ? [...prev, job.id]
                            : prev.filter((id) => id !== job.id),
                        )
                      }
                    />
                    {t("images.selectCompare")}
                  </label>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={() => onReuse(job.result!)}
                  >
                    {t("images.reuseSettings")}
                  </Button>
                </div>
              )}
            </div>
            {isPending(job) && (
              <Button
                type="button"
                variant="outline"
                size="xs"
                disabled={job.state === "cancelling"}
                onClick={() => studioQueue.cancel(job.id)}
              >
                {t("images.cancel")}
              </Button>
            )}
            {job.state === "failed" && job.input && (
              <Button
                type="button"
                variant="outline"
                size="xs"
                disabled={jobs.filter(isPending).length >= QUEUE_LIMIT}
                onClick={() => onRetry(job.id)}
              >
                {t("common.retry")}
              </Button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

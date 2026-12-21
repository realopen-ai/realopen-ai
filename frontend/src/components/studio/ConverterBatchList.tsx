import { Download, Loader2, RotateCcw, Trash2, X } from "lucide-react";
import {
  ConverterBatch,
  isConversionPending,
  type ConversionJob,
} from "@/lib/converterBatch";
import { compatible, type MediaKind } from "@/api/converterClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
import { useState } from "react";

export function ConverterBatchList({
  jobs,
  selectedId,
  batch,
  outputKind,
  onChoose,
}: {
  jobs: ConversionJob[];
  selectedId?: string;
  batch: ConverterBatch;
  outputKind?: MediaKind;
  onChoose: (id: string) => void;
}) {
  const t = useT();
  const [error, setError] = useState("");
  if (!jobs.length) return null;
  return (
    <div className="mt-4 space-y-2">
      <h3 className="text-xs font-medium text-muted-foreground">
        {t("studio.batch.files")}
      </h3>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      <ol className="max-h-80 space-y-2 overflow-y-auto">
        {jobs.map((job) => (
          <li
            key={job.id}
            className={`rounded-xl border p-2.5 ${job.id === selectedId ? "border-primary/50 bg-primary/5" : "border-border/70"}`}
          >
            <div className="flex items-start gap-1.5">
              <button
                type="button"
                className="min-w-0 flex-1 rounded text-start focus-visible:ring-2 focus-visible:ring-ring"
                aria-pressed={job.id === selectedId}
                onClick={() => onChoose(job.id)}
              >
                <span
                  className="block truncate text-xs font-medium"
                  title={job.file.name}
                >
                  {job.file.name}
                </span>
                <span
                  role="status"
                  className="mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground"
                >
                  {["uploading", "running", "cancelling"].includes(
                    job.state,
                  ) && <Loader2 className="size-3 animate-spin" />}
                  {t(`studio.batch.state.${job.state}`)}
                  {job.state === "running" && job.percent != null
                    ? ` · ${job.percent}%`
                    : ""}
                </span>
              </button>
              {job.state === "completed" && job.result && (
                <Button
                  asChild
                  variant="ghost"
                  size="icon-sm"
                  title={t("images.download")}
                  aria-label={t("images.download")}
                >
                  <a
                    href={job.result.download_url}
                    download={job.result.filename}
                  >
                    <Download />
                  </a>
                </Button>
              )}
              {isConversionPending(job) && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  title={t("images.cancel")}
                  aria-label={t("images.cancel")}
                  disabled={job.state === "cancelling"}
                  onClick={() => batch.cancel(job.id)}
                >
                  <X />
                </Button>
              )}
              {["failed", "cancelled"].includes(job.state) && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  title={t("studio.batch.retry")}
                  aria-label={t("studio.batch.retry")}
                  disabled={job.invalid || job.removing}
                  onClick={() => batch.retry(job.id)}
                >
                  <RotateCcw />
                </Button>
              )}
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                disabled={isConversionPending(job) || job.removing}
                title={t("studio.convert.remove")}
                aria-label={t("studio.convert.remove")}
                onClick={async () => {
                  try {
                    await batch.remove(job.id);
                    setError("");
                  } catch (reason) {
                    setError(
                      reason instanceof Error
                        ? reason.message
                        : t("studio.convert.failed"),
                    );
                  }
                }}
              >
                <Trash2 />
              </Button>
            </div>
            {job.state === "running" && (
              <progress
                className="mt-2 h-1 w-full accent-primary"
                aria-label={t("studio.batch.state.running")}
                max={100}
                {...(job.percent != null ? { value: job.percent } : {})}
              />
            )}
            {job.state === "failed" && job.error && (
              <p role="alert" className="mt-2 break-words text-xs text-danger">
                {job.error}
              </p>
            )}
            {job.state === "ready" &&
              job.source &&
              outputKind &&
              !compatible(job.source, outputKind) && (
                <p className="mt-2 text-[11px] text-muted-foreground">
                  {t("studio.batch.incompatible")}
                </p>
              )}
          </li>
        ))}
      </ol>
    </div>
  );
}

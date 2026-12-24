import { useEffect, useRef, useState } from "react";
import { Download, Expand, File, Film, Headphones } from "lucide-react";
import { type ConversionJob } from "@/lib/converterBatch";
import {
  conversionPreviewKind,
  savedPercent,
  type ConverterResult,
} from "@/api/converterClient";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { ConverterPreview } from "./ConverterPreview";
import { useT } from "@/store/settingsStore";
const sizeLabel = (size: number) =>
  size >= 1024 ** 2
    ? `${(size / 1024 ** 2).toFixed(1)} MiB`
    : `${Math.ceil(size / 1024)} KiB`;

function ResultThumbnail({ result }: { result: ConverterResult }) {
  const [failed, setFailed] = useState(false);
  const kind = conversionPreviewKind(result.format);
  const src = mediaPreviewUrl(
    `${result.download_url}?preview=true`,
    window.location.origin,
  );
  const Icon = kind === "audio" ? Headphones : kind === "video" ? Film : File;
  return (
    <div className="relative flex aspect-video w-full items-center justify-center overflow-hidden bg-background/60">
      {src && !failed && kind === "image" ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          className="h-full w-full object-contain"
          onError={() => setFailed(true)}
        />
      ) : src && !failed && kind === "video" ? (
        <video
          src={src}
          muted
          playsInline
          preload="metadata"
          aria-hidden="true"
          className="h-full w-full object-contain"
          onError={() => setFailed(true)}
        />
      ) : (
        <div className="flex flex-col items-center gap-2 text-muted-foreground">
          <Icon className="size-9" />
          <span className="text-[11px] font-medium">
            {result.format.toUpperCase()}
          </span>
        </div>
      )}
      <span
        aria-hidden
        className="absolute right-2 top-2 rounded-md bg-black/50 p-1.5 text-white opacity-0 transition-opacity group-hover/result:opacity-100 group-focus-visible/result:opacity-100"
      >
        <Expand className="size-3.5" />
      </span>
    </div>
  );
}

export function ConvertedResultCards({
  jobs,
  active,
  onPreviewOpenChange,
}: {
  jobs: ConversionJob[];
  active: boolean;
  onPreviewOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  const completed = jobs.flatMap((job) =>
    job.state === "completed" && job.result
      ? [{ id: job.id, result: job.result }]
      : [],
  );
  const [openedId, setOpenedId] = useState("");
  const opened = completed.find((job) => job.id === openedId);
  const open = active && !!opened;
  const trigger = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    onPreviewOpenChange(open);
  }, [open, onPreviewOpenChange]);
  useEffect(() => () => onPreviewOpenChange(false), [onPreviewOpenChange]);
  useEffect(() => {
    if (!active) setOpenedId("");
  }, [active]);
  return (
    <>
      <div className="grid w-full grid-cols-1 gap-3 text-start sm:grid-cols-2 2xl:grid-cols-3">
        {completed.map(({ id, result }) => (
          <article
            key={id}
            className="relative min-w-0 overflow-hidden rounded-xl border border-border/70 bg-background/30 transition-colors hover:border-primary/40"
          >
            <button
              type="button"
              className="group/result block w-full text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
              aria-label={`${t("images.preview")}: ${result.filename}`}
              onClick={(event) => {
                trigger.current = event.currentTarget;
                setOpenedId(id);
              }}
            >
              <ResultThumbnail result={result} />
              <div className="min-w-0 p-3 pe-14">
                <p
                  className="truncate text-xs font-medium"
                  title={result.filename}
                >
                  {result.filename}
                </p>
                <p className="mt-1 text-[11px] text-muted-foreground">
                  {result.format.toUpperCase()} · {sizeLabel(result.size)}
                  {savedPercent(result) !== null && (
                    <span className="text-success">
                      {" "}
                      ·{" "}
                      {t("studio.convert.saved", {
                        percent: savedPercent(result)!,
                      })}
                    </span>
                  )}
                </p>
              </div>
            </button>
            <Button
              asChild
              className="absolute bottom-3 end-3"
              variant="outline"
              size="icon-sm"
              title={t("images.download")}
              aria-label={`${t("images.download")}: ${result.filename}`}
            >
              <a href={result.download_url} download={result.filename}>
                <Download />
              </a>
            </Button>
          </article>
        ))}
      </div>
      <Dialog
        open={open}
        onOpenChange={(value) => {
          if (!value) setOpenedId("");
        }}
      >
        {opened && (
          <DialogContent
            className="max-h-[90dvh] max-w-5xl overflow-y-auto"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              trigger.current?.focus();
            }}
          >
            <DialogTitle className="break-words pe-8 text-sm font-medium">
              {opened.result.filename}
            </DialogTitle>
            <DialogDescription className="mt-1 text-xs text-muted-foreground">
              {opened.result.format.toUpperCase()} ·{" "}
              {sizeLabel(opened.result.size)}
            </DialogDescription>
            <div className="mt-4">
              <ConverterPreview
                key={opened.id}
                src={`${opened.result.download_url}?preview=true`}
                kind={conversionPreviewKind(opened.result.format)}
                label={opened.result.filename}
                active={open}
                shortcutsEnabled={open}
                onFocus={() => {}}
              />
            </div>
            <div className="mt-4 flex justify-end">
              <Button asChild variant="outline">
                <a
                  href={opened.result.download_url}
                  download={opened.result.filename}
                >
                  <Download className="size-4" />
                  {t("images.download")}
                </a>
              </Button>
            </div>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}

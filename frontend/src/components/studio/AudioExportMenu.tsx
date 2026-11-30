import { useEffect, useRef, useState } from "react";
import { ChevronDown, Download, Loader2 } from "lucide-react";
import {
  audioClient,
  type AudioExportFormat,
  type AudioExportCapabilities,
} from "@/api/audioClient";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useT } from "@/store/settingsStore";

export function AudioExportMenu({ clipId }: { clipId: string }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [retry, setRetry] = useState(0);
  const [capabilities, setCapabilities] =
    useState<AudioExportCapabilities | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [optionsError, setOptionsError] = useState(false);
  const download = useRef<AbortController | null>(null);
  useEffect(() => () => download.current?.abort(), [clipId]);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setOptionsError(false);
    setCapabilities(null);
    void audioClient
      .exportCapabilities(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setCapabilities(value);
      })
      .catch(() => {
        if (!controller.signal.aborted) setOptionsError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, retry]);
  async function save(format: AudioExportFormat) {
    const controller = new AbortController();
    download.current?.abort();
    download.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = await audioClient.export(
        clipId,
        format,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(result.blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = result.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch {
      if (!controller.signal.aborted) setError(t("studio.exportError"));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <div className="space-y-2">
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" disabled={busy}>
            {busy ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Download className="size-4" />
            )}
            {t(busy ? "studio.exporting" : "images.download")}
            <ChevronDown className="size-3" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-64">
          {(["wav", "mp3", "flac"] as const).map((format) => (
            <DropdownMenuItem
              key={format}
              disabled={
                format !== "wav" &&
                !capabilities?.formats.some(
                  (value) => value.id === format && value.available,
                )
              }
              onSelect={() => void save(format)}
            >
              {t(`studio.export${format[0].toUpperCase()}${format.slice(1)}`)}
            </DropdownMenuItem>
          ))}
          {loading && (
            <p
              role="status"
              className="px-2 py-2 text-xs text-muted-foreground"
            >
              <Loader2 className="size-3 animate-spin" />
            </p>
          )}
          {optionsError && (
            <p
              role="status"
              className="px-2 py-2 text-xs text-muted-foreground"
            >
              {t("studio.exportOptionsError")}
            </p>
          )}
          {capabilities &&
            capabilities.formats.some((value) => !value.available) && (
              <p className="px-2 py-2 text-xs text-muted-foreground">
                {t("studio.exportSetup")}
              </p>
            )}
          <DropdownMenuItem
            onSelect={(event) => {
              event.preventDefault();
              setRetry((value) => value + 1);
            }}
          >
            {t("studio.exportRefresh")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {busy && (
        <span className="sr-only" role="status">
          {t("studio.exporting")}
        </span>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

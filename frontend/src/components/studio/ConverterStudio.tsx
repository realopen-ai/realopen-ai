import { useEffect, useRef, useState } from "react";
import {
  ArrowRightLeft,
  Download,
  FileUp,
  Loader2,
  Trash2,
} from "lucide-react";
import {
  converterClient,
  compatible,
  conversionPreviewKind,
  type ConverterConfig,
  type ConverterSource,
  type ConverterResult,
  type ConvertOptions,
} from "@/api/converterClient";
import { ConverterPreview } from "./ConverterPreview";
import { studioScheduler } from "@/lib/studioScheduler";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
const field =
  "mt-2 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-ring";
const initial: ConvertOptions = {
  format: "png",
  quality: "balanced",
  max_edge: 0,
  bitrate: 192,
  fps: 12,
  gif_seconds: 10,
};
const bytes = (size: number) =>
  size >= 1024 ** 2
    ? `${(size / 1024 ** 2).toFixed(1)} MiB`
    : `${Math.ceil(size / 1024)} KiB`;

export function ConverterStudio({ active = true }: { active?: boolean }) {
  const t = useT();
  const [config, setConfig] = useState<ConverterConfig | null>(null);
  const [retry, setRetry] = useState(0);
  const [source, setSource] = useState<ConverterSource | null>(null);
  const [sourcePreview, setSourcePreview] = useState("");
  const [focusedPreview, setFocusedPreview] = useState<"source" | "result">(
    "source",
  );
  useEffect(
    () => () => {
      if (sourcePreview) URL.revokeObjectURL(sourcePreview);
    },
    [sourcePreview],
  );
  const [options, setOptions] = useState(initial);
  const [phase, setPhase] = useState<
    "idle" | "uploading" | "waiting" | "converting" | "complete" | "cancelled"
  >("idle");
  const [percent, setPercent] = useState<number | null>(null);
  const [result, setResult] = useState<ConverterResult | null>(null);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(true);
  const controller = useRef<AbortController | null>(null);
  const uploaded = useRef<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const busy = ["uploading", "waiting", "converting"].includes(phase);
  useEffect(() => {
    const request = new AbortController();
    setRefreshing(true);
    void converterClient
      .config(request.signal)
      .then((value) => {
        if (request.signal.aborted) return;
        setConfig(value);
        setError("");
      })
      .catch((reason) => {
        if (!request.signal.aborted) setError(reason.message);
      })
      .finally(() => {
        if (!request.signal.aborted) setRefreshing(false);
      });
    return () => request.abort();
  }, [retry]);
  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );
  const formats =
    config?.formats.filter((item) => source && compatible(source, item.kind)) ||
    [];
  const selected = formats.find((item) => item.id === options.format);
  async function pick(file?: File) {
    if (!file || busy) return;
    if (
      !config?.ready ||
      file.size === 0 ||
      file.size > config.max_upload_bytes
    ) {
      setError(t("studio.convert.fileLimit"));
      return;
    }
    const request = new AbortController();
    controller.current = request;
    setError("");
    setResult(null);
    setPhase("uploading");
    try {
      const value = await converterClient.upload(file, request.signal);
      if (request.signal.aborted) return;
      const previous = uploaded.current;
      uploaded.current = value.id;
      setSourcePreview(URL.createObjectURL(file));
      setFocusedPreview("source");
      setSource(value);
      const preferred = {
        image: "png",
        audio: "mp3",
        video: "mp4",
        animation: "gif",
      }[value.kind];
      const choice =
        config.formats.find(
          (item) => item.id === preferred && item.available,
        ) ||
        config.formats.find(
          (item) => compatible(value, item.kind) && item.available,
        );
      setOptions({
        ...initial,
        format: choice?.id || "png",
        max_edge: value.kind === "animation" ? 1280 : 0,
      });
      setPhase("idle");
      if (previous) void converterClient.remove(previous).catch(() => {});
    } catch (reason) {
      if (!request.signal.aborted) {
        setError(
          reason instanceof Error ? reason.message : t("studio.convert.failed"),
        );
        setPhase("idle");
      }
    }
  }
  async function convert() {
    if (!source || busy || !selected?.available) return;
    const request = new AbortController();
    controller.current = request;
    setError("");
    setResult(null);
    setPercent(null);
    setPhase("waiting");
    try {
      const value = await studioScheduler.run(
        () =>
          converterClient.convert(
            source.id,
            options,
            (event) => {
              if (!request.signal.aborted && event.event === "progress") {
                setPhase("converting");
                setPercent(event.percent ?? null);
              }
            },
            request.signal,
          ),
        request.signal,
      );
      if (!request.signal.aborted) {
        setResult(value);
        setFocusedPreview("result");
        setPhase("complete");
        setPercent(100);
      }
    } catch (reason) {
      if (!request.signal.aborted) {
        setError(
          reason instanceof Error ? reason.message : t("studio.convert.failed"),
        );
        setPhase("idle");
      }
    }
  }
  return (
    <div className="h-full min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-360 space-y-4 px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center gap-3">
          <ArrowRightLeft className="size-4 text-primary" />
          <h2 className="text-sm font-medium">{t("studio.convert.title")}</h2>
          <span className="ms-auto text-xs text-muted-foreground">
            {t("studio.convert.local")}
          </span>
          <Button
            variant="ghost"
            size="sm"
            disabled={busy || refreshing}
            onClick={() => setRetry((value) => value + 1)}
          >
            {t("studio.refresh")}
          </Button>
        </div>
        {error && (
          <p
            role="alert"
            className="rounded-xl border border-danger/30 p-3 text-sm text-danger"
          >
            {error}
          </p>
        )}
        {!config?.ready && (
          <section className="rounded-xl border border-border p-4 text-sm">
            <p>
              {t(
                refreshing ? "studio.convert.checking" : "studio.convert.setup",
              )}
            </p>
            <Button
              size="sm"
              variant="outline"
              className="mt-3"
              disabled={refreshing}
              onClick={() => setRetry((n) => n + 1)}
            >
              {t("studio.refresh")}
            </Button>
          </section>
        )}
        <div className="grid items-start gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
          <div className="space-y-4">
            <section className="rounded-2xl border border-border/70 bg-card p-4">
              <input
                ref={input}
                id="converter-file"
                type="file"
                accept="image/png,image/jpeg,image/webp,image/tiff,image/bmp,image/gif,image/apng,audio/*,video/*,.flac,.ogg,.mkv"
                className="sr-only"
                tabIndex={-1}
                aria-label={t("studio.convert.choose")}
                disabled={busy || !config?.ready}
                onChange={(event) => {
                  void pick(event.target.files?.[0]);
                  event.target.value = "";
                }}
              />
              <button
                type="button"
                disabled={busy || !config?.ready}
                onClick={() => input.current?.click()}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  void pick(event.dataTransfer.files[0]);
                }}
                className="flex w-full flex-col items-center gap-3 rounded-xl border border-dashed border-border bg-background/50 px-4 py-8 text-center transition-colors hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              >
                <FileUp className="size-7 text-muted-foreground" />
                <span className="text-sm font-medium">
                  {t("studio.convert.choose")}
                </span>
                <span className="text-xs text-muted-foreground">
                  {t("studio.convert.fileLimit")}
                </span>
              </button>
              {source && (
                <div className="mt-3 flex items-center gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm" title={source.name}>
                      {source.name}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {t(`studio.convert.kind.${source.kind}`)} ·{" "}
                      {bytes(source.size)}
                      {source.width > 0
                        ? ` · ${source.width} × ${source.height}`
                        : ""}
                      {source.duration > 0
                        ? ` · ${source.duration.toFixed(1)}s`
                        : ""}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    disabled={busy}
                    title={t("studio.convert.remove")}
                    aria-label={t("studio.convert.remove")}
                    onClick={async () => {
                      try {
                        await converterClient.remove(source.id);
                        uploaded.current = null;
                        setSource(null);
                        setSourcePreview("");
                        setResult(null);
                        setPhase("idle");
                        setError("");
                      } catch {
                        setError(t("studio.convert.failed"));
                      }
                    }}
                  >
                    <Trash2 />
                  </Button>
                </div>
              )}
            </section>
            {source && sourcePreview && (
              <section className="rounded-2xl border border-border/70 bg-card p-4">
                <h3 className="mb-3 text-sm font-medium">
                  {t("studio.convert.sourcePreview")}
                </h3>
                <ConverterPreview
                  key={sourcePreview}
                  src={sourcePreview}
                  kind={source.kind === "animation" ? "image" : source.kind}
                  label={source.name}
                  active={active}
                  shortcutsEnabled={active && focusedPreview === "source"}
                  onFocus={() => setFocusedPreview("source")}
                />
              </section>
            )}
            {source && (
              <form
                className="space-y-4 rounded-2xl border border-border/70 bg-card p-4"
                onSubmit={(event) => {
                  event.preventDefault();
                  void convert();
                }}
              >
                <fieldset
                  disabled={busy}
                  className="space-y-4 disabled:opacity-60"
                >
                  <label
                    className="block text-xs font-medium"
                    htmlFor="convert-format"
                  >
                    {t("studio.convert.output")}
                    <select
                      id="convert-format"
                      className={field}
                      value={options.format}
                      onChange={(event) =>
                        setOptions({
                          ...options,
                          format: event.target
                            .value as ConvertOptions["format"],
                        })
                      }
                    >
                      {formats.map((item) => (
                        <option
                          key={item.id}
                          value={item.id}
                          disabled={!item.available}
                        >
                          {item.id.toUpperCase()}
                          {!item.available
                            ? ` · ${t("studio.convert.unavailable")}`
                            : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  {selected?.kind !== "audio" && (
                    <label
                      className="block text-xs font-medium"
                      htmlFor="convert-size"
                    >
                      {t("studio.convert.size")}
                      <select
                        id="convert-size"
                        className={field}
                        value={options.max_edge}
                        onChange={(event) =>
                          setOptions({
                            ...options,
                            max_edge: Number(event.target.value),
                          })
                        }
                      >
                        <option value={0}>
                          {t("studio.convert.originalSize")}
                        </option>
                        {[640, 1280, 1920, 2560, 3840].map((n) => (
                          <option key={n} value={n}>
                            {n}px
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {["jpeg", "webp", "mp4", "webm"].includes(options.format) && (
                    <label
                      className="block text-xs font-medium"
                      htmlFor="convert-quality"
                    >
                      {t("studio.convert.quality")}
                      <select
                        id="convert-quality"
                        className={field}
                        value={options.quality}
                        onChange={(event) =>
                          setOptions({
                            ...options,
                            quality: event.target
                              .value as ConvertOptions["quality"],
                          })
                        }
                      >
                        {(["small", "balanced", "high"] as const).map((q) => (
                          <option key={q} value={q}>
                            {t(`studio.convert.quality.${q}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {["mp3", "ogg", "mp4", "webm"].includes(options.format) &&
                    source.audio && (
                      <label
                        className="block text-xs font-medium"
                        htmlFor="convert-bitrate"
                      >
                        {t("studio.convert.bitrate")}
                        <select
                          id="convert-bitrate"
                          className={field}
                          value={options.bitrate}
                          onChange={(event) =>
                            setOptions({
                              ...options,
                              bitrate: Number(event.target.value),
                            })
                          }
                        >
                          {[128, 192, 320].map((n) => (
                            <option key={n} value={n}>
                              {n} kbps
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  {options.format === "gif" && (
                    <>
                      <label
                        className="block text-xs font-medium"
                        htmlFor="convert-fps"
                      >
                        {t("studio.convert.fps")}
                        <select
                          id="convert-fps"
                          className={field}
                          value={options.fps}
                          onChange={(event) =>
                            setOptions({
                              ...options,
                              fps: Number(event.target.value),
                            })
                          }
                        >
                          {[8, 12, 24].map((n) => (
                            <option key={n} value={n}>
                              {n} fps
                            </option>
                          ))}
                        </select>
                      </label>
                      <label
                        className="block text-xs font-medium"
                        htmlFor="convert-length"
                      >
                        {t("studio.convert.gifLength")}
                        <input
                          id="convert-length"
                          className={field}
                          type="number"
                          min={1}
                          max={30}
                          value={options.gif_seconds}
                          onChange={(event) =>
                            setOptions({
                              ...options,
                              gif_seconds: Number(event.target.value),
                            })
                          }
                        />
                      </label>
                    </>
                  )}
                </fieldset>
                {selected?.kind === "image" && source.kind !== "image" && (
                  <p className="text-xs text-muted-foreground">
                    {t("studio.convert.firstFrame")}
                  </p>
                )}
                <p className="text-xs text-muted-foreground">
                  {t("studio.convert.metadata")}
                  {options.format === "jpeg" && (
                    <> {t("studio.convert.jpegHint")}</>
                  )}
                </p>
                <Button
                  type="submit"
                  disabled={
                    busy ||
                    !selected?.available ||
                    options.gif_seconds < 1 ||
                    options.gif_seconds > 30
                  }
                  className="w-full"
                >
                  <ArrowRightLeft className="size-4" />
                  {t("studio.convert.action")}
                </Button>
              </form>
            )}
          </div>
          <section className="flex min-h-96 flex-col rounded-2xl border border-border/70 bg-card p-5">
            <h3 className="text-sm font-medium">
              {t("studio.convert.result")}
            </h3>
            <div className="flex flex-1 flex-col items-center justify-center gap-4 py-10 text-center">
              {busy ? (
                <>
                  <Loader2 className="size-9 animate-spin text-primary" />
                  <p role="status" className="text-sm">
                    {t(`studio.convert.phase.${phase}`)}
                    {percent !== null && phase === "converting"
                      ? ` · ${percent}%`
                      : ""}
                  </p>
                  {phase === "converting" && (
                    <progress
                      aria-label={t("studio.convert.phase.converting")}
                      className="h-1.5 w-full max-w-xs accent-primary"
                      max={100}
                      {...(percent !== null ? { value: percent } : {})}
                    />
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      controller.current?.abort();
                      setPhase("cancelled");
                      setPercent(null);
                    }}
                  >
                    {t("images.cancel")}
                  </Button>
                </>
              ) : result ? (
                <>
                  <ConverterPreview
                    key={result.download_url + result.filename}
                    src={`${result.download_url}?preview=true`}
                    kind={conversionPreviewKind(result.format)}
                    label={result.filename}
                    active={active}
                    shortcutsEnabled={active && focusedPreview === "result"}
                    onFocus={() => setFocusedPreview("result")}
                  />
                  <p className="max-w-full break-words text-sm font-medium">
                    {result.filename}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {result.format.toUpperCase()} · {bytes(result.size)}
                  </p>
                  <Button asChild>
                    <a href={result.download_url} download={result.filename}>
                      <Download className="size-4" />
                      {t("images.download")}
                    </a>
                  </Button>
                </>
              ) : (
                <>
                  <ArrowRightLeft className="size-10 text-muted-foreground/60" />
                  <p className="max-w-sm text-sm text-muted-foreground">
                    {t(
                      phase === "cancelled"
                        ? "studio.convert.cancelled"
                        : "studio.convert.empty",
                    )}
                  </p>
                </>
              )}
            </div>
            <p className="text-center text-xs text-muted-foreground">
              {t("studio.convert.expiry")}
            </p>
          </section>
        </div>
      </div>
    </div>
  );
}

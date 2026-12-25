import { formatBytes } from "@/lib/format";
import { errorText } from "@/lib/errorText";
import {
  Fragment,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import {
  ArrowRightLeft,
  Download,
  FileText,
  FileUp,
  Loader2,
} from "lucide-react";
import {
  converterClient,
  compatible,
  resultLabel,
  resultPreviewKind,
  canTakeFrames,
  requestOptions,
  savedPercent,
  sourcePreviewKind,
  supportsTargetSize,
  targetSizeValid,
  TARGET_MAX_MB,
  TARGET_MIN_MB,
  type ConverterConfig,
  type ConvertOptions,
} from "@/api/converterClient";
import { TrimControls } from "./TrimControls";
import { trimError, previewTrimRange } from "@/lib/trimRange";
import { ConverterPreview } from "./ConverterPreview";
import {
  ConverterBatch,
  BATCH_LIMIT,
  isConversionPending,
} from "@/lib/converterBatch";
import { ConvertedResultCards } from "./ConvertedResultCards";
import { ConverterBatchList } from "./ConverterBatchList";
import { ConverterPresets } from "./ConverterPresets";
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
  dpi: 150,
  frame_every: 0,
  gif_seconds: 10,
  trim_start: 0,
  trim_end: null,
  target_mb: null,
};

export function ConverterStudio({ active = true }: { active?: boolean }) {
  const t = useT();
  const [config, setConfig] = useState<ConverterConfig | null>(null);
  const [retry, setRetry] = useState(0);
  const [batch] = useState(() => new ConverterBatch());
  const jobs = useSyncExternalStore(batch.subscribe, batch.snapshot);
  const [selectedId, setSelectedId] = useState("");
  const job = jobs.find((item) => item.id === selectedId) || jobs[0];
  const source = job?.source || null;
  const sourcePreview = job?.previewUrl || "";
  const result = job?.result || null;
  const percent = job?.percent ?? null;
  const phase =
    job?.state === "pending"
      ? "uploading"
      : job?.state === "running"
        ? "converting"
        : job?.state || "idle";
  const busy = !!job && isConversionPending(job);
  const anyBusy = jobs.some(isConversionPending);
  const uploading = jobs.some((item) =>
    ["pending", "uploading"].includes(item.state),
  );
  const [focusedPreview, setFocusedPreview] = useState<"source" | "result">(
    "source",
  );
  const [options, setOptions] = useState(initial);
  const compressesPdf = source?.kind === "document" && options.format === "pdf";
  const takesFrames = canTakeFrames(options.format, source);
  const targetMb = requestOptions(options, source).target_mb;
  const [trimEnabled, setTrimEnabled] = useState(false);
  const [previewPosition, setPreviewPosition] = useState<{
    sourceId: string;
    time: number;
  }>();
  const trimReference =
    source && ["audio", "video"].includes(source.kind)
      ? source
      : jobs.find(
          (item) =>
            item.source && ["audio", "video"].includes(item.source.kind),
        )?.source;
  useEffect(() => {
    if (!trimReference && trimEnabled) {
      setTrimEnabled(false);
      setOptions((previous) => ({
        ...previous,
        trim_start: 0,
        trim_end: null,
      }));
    }
  }, [!!trimReference, trimEnabled]);
  const rangeError = trimReference
    ? trimError(trimReference, options, trimEnabled)
    : null;
  const sourceRange = source
    ? previewTrimRange(source, options, trimEnabled)
    : null;
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(true);
  const [zipBusy, setZipBusy] = useState(false);
  const [resultPreviewOpen, setResultPreviewOpen] = useState(false);
  const showResultCards =
    jobs.length > 1 &&
    jobs.some((item) => item.state === "completed" && item.result);
  const archiveRequest = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const initialized = useRef(false);
  useEffect(() => {
    batch.activate();
    return () => {
      batch.dispose();
      archiveRequest.current?.abort();
    };
  }, [batch]);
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
        if (!request.signal.aborted) setError(errorText(reason));
      })
      .finally(() => {
        if (!request.signal.aborted) setRefreshing(false);
      });
    return () => request.abort();
  }, [retry]);
  const formats =
    config?.formats.filter((item) => source && compatible(source, item.kind)) ||
    [];
  const selected = formats.find((item) => item.id === options.format);
  const ready = jobs.filter(
    (item) => item.state === "ready" && !item.removing && item.source,
  );
  const eligible = ready.filter(
    (item) => selected && compatible(item.source!, selected.kind),
  );
  const canReconvert =
    !!source &&
    !!job &&
    !job.removing &&
    ["completed", "failed", "cancelled"].includes(job.state) &&
    !anyBusy;
  useEffect(() => {
    if (!source || !config) {
      if (!jobs.length) {
        initialized.current = false;
        setTrimEnabled(false);
        setOptions((previous) => ({
          ...previous,
          trim_start: 0,
          trim_end: null,
        }));
      }
      return;
    }
    const current = config.formats.find(
      (item) =>
        item.id === options.format &&
        item.available &&
        compatible(source, item.kind),
    );
    if (initialized.current && current) return;
    const preferred = {
      image: "png",
      audio: "mp3",
      video: "mp4",
      animation: "gif",
      document: "png",
    }[source.kind];
    const choice =
      config.formats.find((item) => item.id === preferred && item.available) ||
      config.formats.find(
        (item) => item.available && compatible(source, item.kind),
      );
    initialized.current = true;
    setOptions((previous) => ({ ...previous, format: choice?.id || "png" }));
  }, [source?.id, config, jobs.length]);
  function pick(files: File[]) {
    if (!config?.ready || !files.length) return;
    try {
      batch.add(files, config.max_upload_bytes);
      setError("");
    } catch (reason) {
      setError(errorText(reason, t("studio.convert.failed")));
    }
  }
  function convert() {
    if (
      !selected?.available ||
      zipBusy ||
      rangeError ||
      !targetSizeValid(options, source)
    )
      return;
    const input = {
      ...options,
      gif_seconds: Math.max(1, Math.min(30, options.gif_seconds || 10)),
    };
    if (eligible.length) batch.enqueueReady(input, selected.kind);
    else if (job && canReconvert) batch.enqueue(job.id, input, selected.kind);
    setFocusedPreview("result");
  }
  // Uploads that are not being converted, in the order shown in the list.
  const images = jobs.flatMap((item) =>
    item.source?.kind === "image" &&
    !item.removing &&
    !isConversionPending(item)
      ? [item.source.id]
      : [],
  );
  function downloadAll() {
    const ids = jobs.flatMap((item) =>
      item.state === "completed" && item.source && item.result
        ? [item.source.id]
        : [],
    );
    return downloadTogether(
      ids,
      converterClient.archive,
      "converted-media.zip",
    );
  }
  async function downloadTogether(
    ids: string[],
    build: (ids: string[], signal: AbortSignal) => Promise<Blob>,
    filename: string,
  ) {
    if (!ids.length || zipBusy) return;
    const request = new AbortController();
    archiveRequest.current = request;
    setZipBusy(true);
    setError("");
    try {
      const blob = await build(ids, request.signal);
      if (request.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (reason) {
      if (!request.signal.aborted)
        setError(errorText(reason, t("studio.convert.failed")));
    } finally {
      if (!request.signal.aborted) setZipBusy(false);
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
            disabled={anyBusy || refreshing}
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
        {!!jobs.length && (
          <div className="flex flex-wrap items-center gap-2">
            <p className="me-auto text-xs text-muted-foreground">
              {t("studio.batch.summary", {
                count: jobs.length,
                completed: jobs.filter((item) => item.state === "completed")
                  .length,
              })}
            </p>
            <Button
              variant="ghost"
              size="sm"
              disabled={
                zipBusy ||
                !jobs.some((item) =>
                  ["completed", "failed", "cancelled"].includes(item.state),
                )
              }
              onClick={async () => {
                try {
                  await batch.clearFinished();
                  setError("");
                } catch {
                  setError(t("studio.convert.failed"));
                }
              }}
            >
              {t("images.clearFinished")}
            </Button>
            {anyBusy && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => batch.cancelAll()}
              >
                {t("studio.batch.cancelAll")}
              </Button>
            )}
            {images.length > 1 && (
              <Button
                variant="outline"
                size="sm"
                disabled={zipBusy || anyBusy}
                onClick={() =>
                  void downloadTogether(
                    images,
                    converterClient.combine,
                    "images.pdf",
                  )
                }
              >
                <FileText className="size-4" />
                {t("studio.batch.combinePdf", { count: images.length })}
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={
                zipBusy || !jobs.some((item) => item.state === "completed")
              }
              onClick={() => void downloadAll()}
            >
              {zipBusy ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Download className="size-4" />
              )}
              {t("studio.batch.downloadAll")}
            </Button>
          </div>
        )}
        <div className="grid items-start gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
          <div className="space-y-4">
            <section className="rounded-2xl border border-border/70 bg-card p-4">
              <input
                ref={input}
                id="converter-file"
                type="file"
                multiple
                accept="image/png,image/jpeg,image/webp,image/tiff,image/bmp,image/gif,image/apng,audio/*,video/*,application/pdf,.pdf,.flac,.ogg,.mkv"
                className="sr-only"
                tabIndex={-1}
                aria-label={t("studio.convert.choose")}
                disabled={!config?.ready || jobs.length >= BATCH_LIMIT}
                onChange={(event) => {
                  pick(Array.from(event.target.files || []));
                  event.target.value = "";
                }}
              />
              <button
                type="button"
                disabled={!config?.ready || jobs.length >= BATCH_LIMIT}
                onClick={() => input.current?.click()}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  pick(Array.from(event.dataTransfer.files));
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
              <ConverterBatchList
                jobs={jobs}
                selectedId={job?.id}
                batch={batch}
                outputKind={selected?.kind}
                onChoose={(id) => {
                  setSelectedId(id);
                  setFocusedPreview("source");
                }}
              />
            </section>
            {source && sourcePreview && (
              <section className="rounded-2xl border border-border/70 bg-card p-4">
                <h3 className="mb-3 text-sm font-medium">
                  {t("studio.convert.sourcePreview")}
                </h3>
                <ConverterPreview
                  key={sourcePreview}
                  src={sourcePreview}
                  previewStart={sourceRange?.start ?? 0}
                  previewEnd={sourceRange?.end ?? null}
                  previewPosition={
                    sourceRange && previewPosition?.sourceId === source.id
                      ? previewPosition
                      : undefined
                  }
                  kind={sourcePreviewKind(source, job.file)}
                  label={source.name}
                  active={active && !resultPreviewOpen}
                  shortcutsEnabled={
                    active && !resultPreviewOpen && focusedPreview === "source"
                  }
                  onFocus={() => setFocusedPreview("source")}
                />
                {(source.audio_tracks ?? 0) > 1 && (
                  <p className="mt-3 text-xs text-muted-foreground">
                    {t("studio.convert.audioTracks", {
                      count: source.audio_tracks ?? 0,
                    })}
                  </p>
                )}
                {!!source.subtitle_tracks && (
                  <p className="mt-3 text-xs text-muted-foreground">
                    {t("studio.convert.subtitleTracks")}
                  </p>
                )}
                {!!source.details?.length && (
                  <div className="mt-3 rounded-xl border border-border/70 p-3 text-xs">
                    <h4 className="font-medium">
                      {t("studio.convert.details")}
                    </h4>
                    <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
                      {source.details.map((item) => (
                        <Fragment key={item.kind}>
                          <dt className="text-muted-foreground">
                            {t(`studio.convert.details.${item.kind}`)}
                          </dt>
                          <dd className="line-clamp-2 break-words" dir="auto">
                            {item.value}
                          </dd>
                        </Fragment>
                      ))}
                    </dl>
                    <p className="mt-2 text-muted-foreground">
                      {t("studio.convert.detailsHint")}
                    </p>
                  </div>
                )}
                <fieldset
                  disabled={uploading || zipBusy}
                  className="mt-3 disabled:opacity-60"
                >
                  {trimReference && (
                    <TrimControls
                      source={trimReference}
                      src={
                        jobs.find(
                          (item) => item.source?.id === trimReference.id,
                        )?.previewUrl
                      }
                      active={active && !resultPreviewOpen}
                      onPreviewSeek={(time) => {
                        setPreviewPosition({
                          sourceId: trimReference.id,
                          time,
                        });
                        setFocusedPreview("source");
                        const reference = jobs.find(
                          (item) => item.source?.id === trimReference.id,
                        );
                        if (reference && source?.id !== trimReference.id)
                          setSelectedId(reference.id);
                      }}
                      options={options}
                      enabled={trimEnabled}
                      onEnabledChange={setTrimEnabled}
                      onChange={setOptions}
                    />
                  )}
                </fieldset>
                {sourceRange && ["audio", "video"].includes(source.kind) && (
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    {t("studio.trim.previewHint")}
                  </p>
                )}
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
                  disabled={uploading || zipBusy}
                  className="space-y-4 disabled:opacity-60"
                >
                  <ConverterPresets
                    options={requestOptions(options, source)}
                    formats={formats
                      .filter((item) => item.available)
                      .map((item) => item.id)}
                    canSave={targetSizeValid(options, source)}
                    onApply={(preset) =>
                      setOptions((previous) => ({
                        ...initial,
                        ...preset,
                        trim_start: previous.trim_start,
                        trim_end: previous.trim_end,
                      }))
                    }
                  />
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
                          {item.id === "pdf" && source.kind === "document"
                            ? t("studio.convert.compressPdf")
                            : item.id.toUpperCase()}
                          {!item.available
                            ? ` · ${t("studio.convert.unavailable")}`
                            : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  {source.kind === "document" && !compressesPdf && (
                    <label
                      className="block text-xs font-medium"
                      htmlFor="convert-dpi"
                    >
                      {t("studio.convert.dpi")}
                      <select
                        id="convert-dpi"
                        className={field}
                        value={options.dpi}
                        onChange={(event) =>
                          setOptions({
                            ...options,
                            dpi: Number(event.target.value),
                          })
                        }
                      >
                        {[72, 150, 300].map((n) => (
                          <option key={n} value={n}>
                            {n} dpi
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {takesFrames && (
                    <label
                      className="block text-xs font-medium"
                      htmlFor="convert-frames"
                    >
                      {t("studio.convert.frames")}
                      <select
                        id="convert-frames"
                        className={field}
                        value={options.frame_every}
                        onChange={(event) =>
                          setOptions({
                            ...options,
                            frame_every: Number(event.target.value),
                          })
                        }
                      >
                        <option value={0}>
                          {t("studio.convert.framesOne")}
                        </option>
                        {[1, 2, 5, 10, 30, 60].map((n) => (
                          <option key={n} value={n}>
                            {t("studio.convert.framesEvery", { seconds: n })}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {(selected?.kind === "image" ||
                    selected?.kind === "video" ||
                    selected?.kind === "animation") &&
                    source.kind !== "document" && (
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
                  {(["jpeg", "webp", "mp4", "webm"].includes(options.format) ||
                    compressesPdf) && (
                    <label
                      className="block text-xs font-medium"
                      htmlFor="convert-quality"
                    >
                      {t("studio.convert.quality")}
                      <select
                        id="convert-quality"
                        className={field}
                        value={targetMb == null ? options.quality : "target"}
                        onChange={(event) =>
                          setOptions(
                            event.target.value === "target"
                              ? { ...options, target_mb: 10 }
                              : {
                                  ...options,
                                  target_mb: null,
                                  quality: event.target
                                    .value as ConvertOptions["quality"],
                                },
                          )
                        }
                      >
                        {(["small", "balanced", "high"] as const).map((q) => (
                          <option key={q} value={q}>
                            {t(`studio.convert.quality.${q}`)}
                          </option>
                        ))}
                        {supportsTargetSize(options.format, source) &&
                          !(takesFrames && options.frame_every) && (
                            <option value="target">
                              {t("studio.convert.quality.target")}
                            </option>
                          )}
                      </select>
                    </label>
                  )}
                  {supportsTargetSize(options.format, source) &&
                    targetMb != null && (
                      <label
                        className="block text-xs font-medium"
                        htmlFor="convert-target"
                      >
                        {t("studio.convert.target")}
                        <input
                          id="convert-target"
                          className={field}
                          type="number"
                          min={TARGET_MIN_MB}
                          max={TARGET_MAX_MB}
                          step="any"
                          value={Number.isFinite(targetMb) ? targetMb : ""}
                          aria-invalid={!targetSizeValid(options, source)}
                          aria-describedby="convert-target-hint"
                          onChange={(event) =>
                            setOptions({
                              ...options,
                              target_mb: event.target.valueAsNumber,
                            })
                          }
                        />
                        <span
                          id="convert-target-hint"
                          className="mt-1 block font-normal text-muted-foreground"
                        >
                          {t("studio.convert.targetHint")}
                        </span>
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
                      {!trimEnabled && (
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
                      )}
                    </>
                  )}
                </fieldset>
                {source.kind === "document" && (
                  <p className="text-xs text-muted-foreground">
                    {compressesPdf
                      ? t("studio.convert.pdfCompress")
                      : t("studio.convert.pdfPages", {
                          count: source.pages ?? 1,
                        })}
                  </p>
                )}
                {selected?.kind === "image" &&
                  ["video", "animation"].includes(source.kind) && (
                    <p className="text-xs text-muted-foreground">
                      {t(
                        options.frame_every
                          ? "studio.convert.framesZip"
                          : trimEnabled
                            ? "studio.trim.frameAtStart"
                            : "studio.convert.firstFrame",
                      )}
                    </p>
                  )}
                <p className="text-xs text-muted-foreground">
                  {t("studio.convert.metadata")}
                  {options.format === "jpeg" && (
                    <> {t("studio.convert.jpegHint")}</>
                  )}
                </p>
                {ready.length > eligible.length && (
                  <p className="text-xs text-muted-foreground">
                    {t("studio.batch.incompatibleHint", {
                      count: ready.length - eligible.length,
                    })}
                  </p>
                )}
                <Button
                  type="submit"
                  disabled={
                    uploading ||
                    !!rangeError ||
                    !targetSizeValid(options, source) ||
                    zipBusy ||
                    (!eligible.length && !canReconvert) ||
                    !selected?.available ||
                    (options.format === "gif" &&
                      !trimEnabled &&
                      (options.gif_seconds < 1 || options.gif_seconds > 30))
                  }
                  className="w-full"
                >
                  <ArrowRightLeft className="size-4" />
                  {eligible.length > 1
                    ? t("studio.batch.convertCount", { count: eligible.length })
                    : t("studio.convert.action")}
                </Button>
              </form>
            )}
          </div>
          <section className="flex min-h-96 flex-col rounded-2xl border border-border/70 bg-card p-5">
            <h3 className="text-sm font-medium">
              {t(
                jobs.length > 1
                  ? "studio.batch.results"
                  : "studio.convert.result",
              )}
            </h3>
            <div className="flex flex-1 flex-col items-center justify-center gap-4 py-10 text-center">
              {showResultCards ? (
                <ConvertedResultCards
                  jobs={jobs}
                  active={active}
                  onPreviewOpenChange={setResultPreviewOpen}
                />
              ) : busy ? (
                <>
                  <Loader2 className="size-9 animate-spin text-primary" />
                  <p role="status" className="text-sm">
                    {t(`studio.batch.state.${job?.state || "pending"}`)}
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
                      if (job) batch.cancel(job.id);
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
                    kind={resultPreviewKind(result)}
                    label={result.filename}
                    active={active}
                    shortcutsEnabled={active && focusedPreview === "result"}
                    onFocus={() => setFocusedPreview("result")}
                  />
                  <p className="max-w-full break-words text-sm font-medium">
                    {result.filename}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {resultLabel(result)} · {formatBytes(result.size)}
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

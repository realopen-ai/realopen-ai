import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import {
  transcriptionQueue,
  transcriptPending,
} from "@/lib/transcriptionQueue";
import { TranscriptionQueuePanel } from "./TranscriptionQueuePanel";
import { confirmDialog } from "@/lib/appDialogs";
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
} from "react";
import "../workspace/image-compare-slider.css";
import { useSearchParams } from "react-router-dom";
import {
  Check,
  Film,
  ArrowRightLeft,
  ChevronDown,
  Download,
  Expand,
  ImagePlus,
  Headphones,
  ListOrdered,
  Images,
  Loader2,
  RectangleHorizontal,
  RectangleVertical,
  RotateCcw,
  Shuffle,
  SlidersHorizontal,
  Sparkles,
  Square,
  Type,
  Trash2,
} from "lucide-react";
import {
  imagesClient,
  prepareImageModel,
  type ImageConfig,
  type ImageGeneration,
  type ImageOptions,
  type GenerationInput,
} from "@/api/imagesClient";
import { installModuleModels, toggleModule } from "@/api/client";
import { ReferenceImages } from "./ReferenceImages";
import { MaskEditor } from "@/components/workspace/MaskEditor";
import { PromptEnhancer } from "@/components/workspace/PromptEnhancer";
import { useImageViewerStore } from "@/store/imageViewerStore";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/primitives";
import { MobileMenuButton } from "@/components/layout/Sidebar";

import {
  canStartImage,
  dimensionPreset,
  initialDraft as initial,
  normalizeDraft,
  type StudioDraft as Draft,
} from "@/lib/studioState";
import { studioQueue, isPending, QUEUE_LIMIT } from "@/lib/imageQueue";
import { GenerationQueue } from "./GenerationQueue";
import { VideoStudio } from "./VideoStudio";
import { VideoQueuePanel } from "./VideoQueuePanel";
import { videoQueue, videoPending } from "@/lib/videoQueue";
import { ConverterStudio } from "./ConverterStudio";
import { AudioStudio } from "./AudioStudio";
import { AudioQueuePanel } from "./AudioQueuePanel";
import { StudioLibrary } from "./StudioLibrary";
import { audioQueue } from "@/lib/audioQueue";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { formatNumber } from "@/lib/format";
import { jobText } from "@/lib/jobText";

const field =
  "w-full min-w-0 rounded-lg border border-border/70 bg-background/70 px-3 py-2.5 text-[13px] outline-none transition-colors focus:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring/30 disabled:opacity-50";
const draftKey = "realopen-ai-image-studio";
function savedDraft(): Draft {
  try {
    const value = JSON.parse(localStorage.getItem(draftKey) || "null");
    return normalizeDraft(value);
  } catch {
    return initial;
  }
}
function fromGeneration(value: ImageGeneration): Draft {
  return {
    ...value.parameters,
    prompt: value.prompt,
    model: value.model,
    random: false,
    seed: String(value.seed),
    referenceMode: value.parameters.mode === "references",
    references: (value.reference_urls || []).map((_, index) => ({
      generation_id: value.id,
      reference_index: index + 1,
    })),
    imageMode: !!value.source_url,
    inpaint: !!value.mask_url,
    maskGenerationId: value.mask_url ? value.id : "",
    strength: value.parameters.strength ?? 0.6,
    sourceGenerationId: value.source_url ? value.id : "",
    sourceVariant: "source",
  };
}

function StudioImage(props: React.ImgHTMLAttributes<HTMLImageElement>) {
  const t = useT();
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [props.src]);
  return failed ? (
    <span
      role="status"
      className="flex min-h-16 items-center justify-center p-2 text-xs text-muted-foreground"
    >
      {t("lens.imageUnavailable")}
    </span>
  ) : (
    <img {...props} onError={() => setFailed(true)} />
  );
}

/** Media modes share a shell; keep visited workspaces mounted to preserve drafts. */
export function StudioPage() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const mode =
    params.get("mode") === "convert"
      ? "convert"
      : params.get("mode") === "video"
        ? "video"
        : params.get("mode") === "audio"
          ? "audio"
          : "image";
  const [videoVisited, setVideoVisited] = useState(mode === "video");
  const [audioVisited, setAudioVisited] = useState(mode === "audio");
  const [convertVisited, setConvertVisited] = useState(mode === "convert");
  const [queueOpen, setQueueOpen] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const jobs = useSyncExternalStore(
    studioQueue.subscribe,
    studioQueue.snapshot,
  );
  const audioJobs = useSyncExternalStore(
    audioQueue.subscribe,
    audioQueue.snapshot,
  );
  const videoJobs = useSyncExternalStore(
    videoQueue.subscribe,
    videoQueue.snapshot,
  );
  const transcriptJobs = useSyncExternalStore(
    transcriptionQueue.subscribe,
    transcriptionQueue.snapshot,
  );
  const failed =
    transcriptJobs.filter((job) => job.state === "failed").length +
    videoJobs.filter((job) => job.state === "failed").length +
    jobs.filter((job) => job.state === "failed").length +
    audioJobs.filter((job) => job.state === "failed").length;
  const pending =
    transcriptJobs.filter(transcriptPending).length +
    videoJobs.filter(videoPending).length +
    jobs.filter(isPending).length +
    audioJobs.filter((job) =>
      ["waiting", "running", "cancelling"].includes(job.state),
    ).length;
  useEffect(() => {
    if (mode === "video") setVideoVisited(true);
    if (mode === "audio") setAudioVisited(true);
    if (mode === "convert") setConvertVisited(true);
  }, [mode]);
  function switchMode(value: "image" | "audio" | "video" | "convert") {
    const next = new URLSearchParams(params);
    next.set("mode", value);
    setParams(next);
  }
  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-background">
      <header className="shrink-0 border-b border-border/60">
        <div className="mx-auto flex max-w-360 flex-wrap items-center gap-3 px-4 py-3 sm:px-6">
          <MobileMenuButton />
          <Sparkles className="size-5 text-primary" />
          <div>
            <h1 className="text-lg font-semibold tracking-tight">
              {t("studio.title")}
            </h1>
            <p className="hidden text-xs text-muted-foreground sm:block">
              {t("studio.description")}
            </p>
          </div>
          <div className="ms-auto flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setQueueOpen(true)}
            >
              <ListOrdered className="size-4" />
              <span>{t("studio.queue")}</span>
              {failed > 0 && (
                <span
                  title={t("images.job.failed")}
                  className="rounded-full bg-danger/10 px-2 text-xs text-danger"
                >
                  {failed} !
                </span>
              )}
              {pending > 0 && (
                <span className="rounded-full bg-primary/15 px-2 py-0.5 text-xs tabular-nums text-primary">
                  {pending}
                </span>
              )}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setLibraryOpen(true)}
            >
              <Images className="size-4" />
              <span className="hidden sm:inline">{t("studio.library")}</span>
              <span className="sr-only sm:hidden">{t("studio.library")}</span>
            </Button>
          </div>
          <nav
            aria-label={t("studio.mediaModes")}
            className="flex w-full gap-1"
          >
            {(["image", "audio", "video", "convert"] as const).map((value) => (
              <Button
                key={value}
                variant={mode === value ? "secondary" : "ghost"}
                size="sm"
                aria-current={mode === value ? "page" : undefined}
                onClick={() => switchMode(value)}
              >
                {value === "image" ? (
                  <Images className="size-4" />
                ) : value === "video" ? (
                  <Film className="size-4" />
                ) : value === "audio" ? (
                  <Headphones className="size-4" />
                ) : (
                  <ArrowRightLeft className="size-4" />
                )}
                {t(`studio.${value}`)}
              </Button>
            ))}
          </nav>
        </div>
      </header>
      <div hidden={mode !== "image"} className="min-h-0 flex-1">
        <CreateImages queueOpen={queueOpen} onQueueOpenChange={setQueueOpen} />
      </div>
      {videoVisited && (
        <div hidden={mode !== "video"} className="min-h-0 flex-1">
          <VideoStudio active={mode === "video"} />
        </div>
      )}
      {audioVisited && (
        <div hidden={mode !== "audio"} className="min-h-0 flex-1">
          <AudioStudio active={mode === "audio"} />
        </div>
      )}
      {convertVisited && (
        <div hidden={mode !== "convert"} className="min-h-0 flex-1">
          <ConverterStudio active={mode === "convert"} />
        </div>
      )}
      <StudioLibrary
        open={libraryOpen}
        onOpenChange={setLibraryOpen}
        onImage={(value) => {
          const next = new URLSearchParams(params);
          next.set("mode", "image");
          next.set("generation", value.id);
          setParams(next);
        }}
        onVideo={(value) => {
          const next = new URLSearchParams(params);
          next.set("mode", "video");
          next.set("video", value.id);
          next.delete("animate");
          setParams(next);
        }}
        onAnimate={(value) => {
          const next = new URLSearchParams(params);
          next.set("mode", "video");
          next.set("animate", value.id);
          next.delete("video");
          setParams(next);
        }}
        onAudio={(value) => {
          const next = new URLSearchParams(params);
          next.set("mode", "audio");
          next.set("clip", value.id);
          if (value.original_url) next.set("audioMode", "enhance");
          else next.delete("audioMode");
          setParams(next);
        }}
      />
    </div>
  );
}

function CreateImages({
  queueOpen,
  onQueueOpenChange,
}: {
  queueOpen: boolean;
  onQueueOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const openViewer = useImageViewerStore((s) => s.open);
  const [draft, setDraft] = useState<Draft>(savedDraft);
  const [maskData, setMaskData] = useState<string | null>(null);
  const [sourceData, setSourceData] = useState<string | null>(null);
  const [readingReferences, setReadingReferences] = useState(false);
  const [readingSource, setReadingSource] = useState(false);
  const sourceRead = useRef(0);
  const sourceReader = useRef<FileReader | null>(null);
  const installingRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [config, setConfig] = useState<ImageConfig | null>(null);
  const [history, setHistory] = useState<ImageGeneration[]>([]);
  const [more, setMore] = useState(false);
  const [selected, setSelected] = useState<ImageGeneration | null>(null);
  const [error, setError] = useState<string | null>(null);
  const jobs = useSyncExternalStore(
    studioQueue.subscribe,
    studioQueue.snapshot,
  );
  const currentJob = jobs.find(
    (job) => job.state === "running" || job.state === "cancelling",
  );
  const busy = !!currentJob;
  const [batchCount, setBatchCount] = useState(1);
  const [mobileView, setMobileView] = useState<"create" | "results">("create");
  const seenResults = useRef(
    new Set(jobs.flatMap((job) => (job.result ? [job.result.id] : []))),
  );
  const seenErrors = useRef(
    new Set(jobs.filter((job) => job.state === "failed").map((job) => job.id)),
  );
  const [restoring, setRestoring] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [enhancingPrompt, setEnhancingPrompt] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [status, setStatus] = useState("");
  const progress = {
    done: currentJob?.done ?? 0,
    total: currentJob?.total ?? 0,
  };
  const [elapsed, setElapsed] = useState(0);
  const [mode, setMode] = useState<"original" | "enhanced" | "compare">(
    "enhanced",
  );
  const [split, setSplit] = useState(50);
  const mounted = useRef(true);
  const model = config?.models.find((m) => m.id === draft.model);
  const modelReady = !!model?.installed && model.available !== false;
  const patch = (value: Partial<Draft>) => {
    setError(null);
    if (!busy && !installing) setStatus("");
    if (
      value.width !== undefined ||
      value.height !== undefined ||
      value.model !== undefined
    ) {
      setMaskData(null);
      value = { ...value, maskGenerationId: "" };
    }
    setDraft((prev) => ({ ...prev, ...value }));
  };
  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        localStorage.setItem(
          draftKey,
          JSON.stringify({
            ...draft,
            references: draft.references?.some((ref) => ref.image)
              ? []
              : draft.references,
          }),
        );
      } catch {
        /* Optional persistence. */
      }
    }, 300);
    return () => window.clearTimeout(timer);
  }, [draft]);
  useEffect(() => {
    mounted.current = true;
    const controller = new AbortController();
    void Promise.all([
      imagesClient.config(controller.signal),
      imagesClient.history(0, controller.signal),
    ])
      .then(([cfg, recent]) => {
        if (controller.signal.aborted) return;
        setConfig(cfg);
        setHistory((prev) => [
          ...prev,
          ...recent.items.filter(
            (row) => !prev.some((old) => old.id === row.id),
          ),
        ]);
        setMore(recent.more);
        setDraft((prev) => normalizeDraft(prev, cfg));
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      });
    return () => {
      mounted.current = false;
      controller.abort();
      sourceReader.current?.abort();
      installingRequest.current?.abort();
      historyRequest.current?.abort();
    };
  }, []);
  const selectedId = params.get("generation");
  const previousSelectedId = useRef(selectedId);
  useEffect(() => {
    const changed = previousSelectedId.current !== selectedId;
    previousSelectedId.current = selectedId;
    if (!selectedId) {
      setRestoring(false);
      if (changed) {
        sourceRead.current++;
        sourceReader.current?.abort();
        setReadingSource(false);
        setSelected(null);
        setSourceData(null);
        setMaskData(null);
        setDraft(normalizeDraft(initial, config ?? undefined));
        setError(null);
        setStatus("");
      }
      return;
    }
    if (selected?.id === selectedId) {
      setRestoring(false);
      return;
    }
    setRestoring(true);
    setStatus("");
    setSelected(null);
    setSourceData(null);
    setMaskData(null);
    sourceRead.current++;
    setReadingSource(false);
    setError(null);
    const controller = new AbortController();
    void imagesClient
      .detail(selectedId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          setSelected(value);
          setMobileView("results");
          sourceRead.current++;
          setReadingSource(false);
          setSourceData(null);
          setMaskData(null);
          setDraft(fromGeneration(value));
          setMode("enhanced");
          setRestoring(false);
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) {
          setError(errorText(reason));
          setRestoring(false);
        }
      });
    return () => controller.abort();
  }, [selectedId]);
  useEffect(() => {
    if (!busy) return;
    setElapsed(0);
    const timer = window.setInterval(
      () =>
        setElapsed(
          Math.floor((Date.now() - (currentJob?.started ?? Date.now())) / 1000),
        ),
      1000,
    );
    return () => clearInterval(timer);
  }, [busy, currentJob?.id]);
  function choose(value: ImageGeneration, reuse = false) {
    if (
      deleting ||
      installing ||
      readingSource ||
      readingReferences ||
      enhancingPrompt
    )
      return;
    setSelected(value);
    setMobileView(reuse ? "create" : "results");
    setError(null);
    setStatus("");
    setRestoring(false);
    sourceRead.current++;
    setReadingSource(false);
    setSourceData(null);
    setMaskData(null);
    setDraft(fromGeneration(value));
    setMode("enhanced");
    const next = new URLSearchParams(params);
    next.set("generation", value.id);
    next.set("mode", "image");
    setParams(next);
  }
  function draftInput(): GenerationInput {
    return {
      prompt: draft.prompt.trim(),
      model: draft.model,
      seed: draft.random
        ? null
        : /^\d+$/.test(draft.seed)
          ? Number(draft.seed)
          : NaN,
      ...(draft.referenceMode ? { references: draft.references || [] } : {}),
      ...(draft.imageMode && !draft.referenceMode
        ? {
            strength: draft.strength,
            ...(draft.inpaint
              ? maskData
                ? { mask_image: maskData.split(",")[1] }
                : { mask_generation_id: draft.maskGenerationId }
              : {}),
            ...(sourceData
              ? { source_image: sourceData.split(",")[1] }
              : {
                  source_generation_id: draft.sourceGenerationId,
                  source_variant: draft.sourceVariant,
                }),
          }
        : {}),
      options: {
        width: draft.width,
        height: draft.height,
        steps: draft.steps,
        upscaler: draft.upscaler,
      },
    };
  }
  const blocked =
    enhancingPrompt ||
    readingSource ||
    readingReferences ||
    installing ||
    restoring ||
    deleting;
  const canStart = (input: GenerationInput) =>
    canStartImage(
      input,
      config,
      blocked || jobs.filter(isPending).length >= QUEUE_LIMIT,
    );
  function start(input?: GenerationInput) {
    const request = input ?? draftInput();
    const count = input ? 1 : batchCount;
    if (!canStart(request)) return;
    try {
      studioQueue.enqueue(request, count);
      setMobileView("results");
      setError(null);
    } catch (reason) {
      setError(jobText((reason as Error).message));
    }
  }
  useEffect(() => {
    const failures = jobs.filter(
      (job) => job.state === "failed" && !seenErrors.current.has(job.id),
    );
    failures.forEach((job) => seenErrors.current.add(job.id));
    if (failures.length)
      setError(jobText(failures[failures.length - 1].message));
    const results = jobs
      .flatMap((job) =>
        job.result && !seenResults.current.has(job.result.id)
          ? [job.result]
          : [],
      )
      .reverse();
    if (!results.length) return;
    results.forEach((value) => seenResults.current.add(value.id));
    setHistory((prev) => [
      ...results,
      ...prev.filter((row) => !results.some((value) => value.id === row.id)),
    ]);
    // Keep the editable draft untouched while queued requests finish.
    const latest = results[0];
    setSelected(latest);
    setMode("enhanced");
    setStatus(t("images.saved"));
    const next = new URLSearchParams(window.location.search);
    next.set("generation", latest.id);
    setParams(next, { replace: true });
  }, [jobs]);
  async function install() {
    if (
      installingRequest.current ||
      busy ||
      enhancingPrompt ||
      readingSource ||
      readingReferences
    )
      return;
    const controller = new AbortController();
    installingRequest.current = controller;
    setInstalling(true);
    setError(null);
    try {
      if (!config?.module_enabled) {
        const enabled = await toggleModule(
          "image_generation",
          true,
          controller.signal,
        );
        if (!enabled) throw new Error(t("images.failed"));
      }
      if (model?.backend === "ollama") {
        const cfg = await imagesClient.config(controller.signal);
        if (!controller.signal.aborted && mounted.current) {
          setConfig(cfg);
          setStatus("");
        }
        return;
      }
      if (model?.multi_reference) {
        await prepareImageModel(model.id, controller.signal, (message) => {
          if (mounted.current && !controller.signal.aborted)
            setStatus(jobText(message));
        });
        const cfg = await imagesClient.config(controller.signal);
        if (mounted.current && !controller.signal.aborted) {
          setConfig(cfg);
          setStatus(t("images.ready"));
        }
        return;
      }
      let failure = "";
      const ok = await installModuleModels(
        "image_generation",
        (event) => {
          if (controller.signal.aborted || !mounted.current) return;
          if (event.event === "pull_error") failure = String(event.error);
          if (event.event === "pull_status")
            setStatus(jobText(String(event.status)));
        },
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      if (!ok || failure) throw new Error(failure || t("images.failed"));
      const cfg = await imagesClient.config(controller.signal);
      if (controller.signal.aborted || !mounted.current) return;
      setConfig(cfg);
      setDraft((prev) => normalizeDraft(prev, cfg));
      setStatus(t("images.ready"));
    } catch (reason) {
      if (!controller.signal.aborted && mounted.current)
        setError(errorText(reason, t("images.failed")));
    } finally {
      installingRequest.current = null;
      if (mounted.current) setInstalling(false);
    }
  }
  async function loadMore() {
    if (historyRequest.current || !more) return;
    const controller = new AbortController();
    historyRequest.current = controller;
    setLoadingHistory(true);
    try {
      const value = await imagesClient.history(
        history.length,
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      setHistory((prev) => [
        ...prev,
        ...value.items.filter((row) => !prev.some((old) => old.id === row.id)),
      ]);
      setMore(value.more);
    } catch (reason) {
      if (!controller.signal.aborted && mounted.current)
        setError(errorText(reason, t("images.failed")));
    } finally {
      historyRequest.current = null;
      if (mounted.current) setLoadingHistory(false);
    }
  }
  async function deleteSelected() {
    if (
      !selected ||
      busy ||
      installing ||
      deleting ||
      restoring ||
      enhancingPrompt ||
      readingSource ||
      readingReferences
    )
      return;
    if (
      !(await confirmDialog(t("images.deleteConfirm"), {
        confirmLabel: t("images.deleteGeneration"),
        danger: true,
      }))
    )
      return;
    const id = selected.id;
    setDeleting(true);
    try {
      await imagesClient.delete(id);
      if (!mounted.current) return;
      setHistory((prev) => prev.filter((row) => row.id !== id));
      const next = new URLSearchParams(params);
      next.delete("generation");
      setParams(next, { replace: true });
    } catch (reason) {
      if (mounted.current) setError(errorText(reason, t("images.failed")));
    } finally {
      if (mounted.current) setDeleting(false);
    }
  }
  let invalid = "";
  if (model) {
    if (
      [draft.width, draft.height].some(
        (n) =>
          !Number.isInteger(n) ||
          n < model.min_dimension ||
          n > model.max_dimension ||
          n % model.dimension_step,
      )
    )
      invalid = t("images.invalidDimensions").replace(
        "{step}",
        String(model.dimension_step),
      );
    else if (draft.width * draft.height > model.max_pixels)
      invalid = t("images.tooLarge");
    else if (
      !Number.isInteger(draft.steps) ||
      draft.steps < model.min_steps ||
      draft.steps > model.max_steps
    )
      invalid = t("images.invalidSteps");
    else if (!model.upscalers.includes(draft.upscaler))
      invalid = t("images.unsupportedEnhancement");
    else if (
      !draft.random &&
      (!/^\d+$/.test(draft.seed) || Number(draft.seed) > 4294967295)
    )
      invalid = t("images.invalidSeed");
  }
  const canRun =
    canStart(draftInput()) &&
    jobs.filter(isPending).length + batchCount <= QUEUE_LIMIT;
  const displayed = selected
    ? mode === "original"
      ? selected.original_url
      : selected.image_url
    : "";
  const sourceUrl =
    sourceData ||
    (draft.sourceGenerationId
      ? `/api/images/generations/${encodeURIComponent(draft.sourceGenerationId)}/image?variant=${draft.sourceVariant}`
      : "");
  const inputFor = (
    value: ImageGeneration,
    variation = false,
  ): GenerationInput => ({
    prompt: value.prompt,
    model: value.model,
    seed: variation ? null : value.seed,
    options: {
      width: value.parameters.width,
      height: value.parameters.height,
      steps: value.parameters.steps,
      upscaler: value.parameters.upscaler,
    },
    ...(value.reference_urls?.length
      ? {
          references: value.reference_urls.map((_, index) => ({
            generation_id: value.id,
            reference_index: index + 1,
          })),
        }
      : {}),
    ...(value.mask_url ? { mask_generation_id: value.id } : {}),
    ...(value.source_url
      ? {
          source_generation_id: value.id,
          source_variant: "source" as const,
          strength: value.parameters.strength ?? 0.6,
        }
      : {}),
  });
  const recentImages = (
    <section className="rounded-2xl border border-border/70 bg-card/60 p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h2 className="text-[13px] font-medium text-foreground">
          {t("images.history")}
        </h2>
        {history.length > 0 && (
          <span className="rounded-md bg-secondary px-1.5 py-0.5 text-[10px] tabular-nums text-muted-foreground">
            {history.length}
            {more ? "+" : ""}
          </span>
        )}
        {more && (
          <Button
            variant="ghost"
            size="xs"
            className="ms-auto"
            disabled={loadingHistory}
            onClick={() => void loadMore()}
          >
            {t("lens.loadMore")}
          </Button>
        )}
      </div>
      {!history.length ? (
        <p className="py-3 text-center text-[11.5px] text-muted-foreground">
          {t("images.emptyHistory")}
        </p>
      ) : (
        <div className="flex gap-2 overflow-x-auto pb-1 xl:grid xl:grid-cols-2 xl:overflow-visible">
          {history.map((value) => (
            <button
              key={value.id}
              type="button"
              disabled={readingReferences}
              title={value.prompt}
              aria-label={value.prompt}
              onClick={() => choose(value)}
              className={cn(
                "w-[104px] xl:w-auto shrink-0 overflow-hidden rounded-lg border bg-card text-start transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                selected?.id === value.id
                  ? "border-primary/60 ring-2 ring-primary/10"
                  : "border-border/70 hover:border-primary/30",
              )}
            >
              <StudioImage
                src={value.thumbnail_url}
                alt=""
                loading="lazy"
                className="aspect-4/3 w-full object-cover"
              />
              <span className="block truncate px-1.5 py-1 text-[10px] text-muted-foreground">
                {value.prompt}
              </span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-background">
      <div className="mx-auto flex w-full max-w-360 items-center gap-2 px-4 pt-3 text-xs sm:px-6">
        <span className="text-muted-foreground">
          {t(draft.imageMode ? "studio.editImage" : "studio.createImage")}
        </span>
        <StatusDot
          className="ms-auto"
          tone={config?.module_enabled && modelReady ? "success" : "neutral"}
          label={t(
            model?.available === false && model.installed
              ? "images.backendUnavailable"
              : config?.module_enabled && modelReady
                ? "images.ready"
                : "images.notInstalled",
          )}
        />
      </div>
      <Sheet open={queueOpen} onOpenChange={onQueueOpenChange}>
        <SheetContent
          aria-describedby={undefined}
          className="w-full overflow-y-auto sm:w-[680px] sm:max-w-[90vw]"
        >
          <SheetTitle>{t("studio.queue")}</SheetTitle>
          <p className="my-3 text-xs text-muted-foreground">
            {t("studio.queueHint")}
          </p>
          {!jobs.length && (
            <p className="my-3 text-sm text-muted-foreground">
              {t("studio.noImageJobs")}
            </p>
          )}
          <div className="space-y-4">
            <GenerationQueue
              jobs={jobs}
              onChoose={(value) => {
                setSelected(value);
                setMobileView("results");
                setMode("enhanced");
                const next = new URLSearchParams(params);
                next.set("generation", value.id);
                next.set("mode", "image");
                onQueueOpenChange(false);
                setParams(next, { replace: true });
              }}
              onReuse={(value) => {
                choose(value, true);
                onQueueOpenChange(false);
              }}
              onRetry={(id) => {
                setError(null);
                studioQueue.retry(id);
              }}
            />

            <AudioQueuePanel
              onChoose={(value) => {
                const next = new URLSearchParams(params);
                next.set("mode", "audio");
                next.set("clip", value.id);
                setParams(next);
                onQueueOpenChange(false);
              }}
            />
          </div>
          <TranscriptionQueuePanel
            onOpen={(id) => {
              const next = new URLSearchParams(params);
              next.set("mode", "audio");
              next.set("audioMode", "transcribe");
              next.set("transcript", id);
              setParams(next);
              onQueueOpenChange(false);
            }}
          />
          <VideoQueuePanel
            onOpen={(value) => {
              const next = new URLSearchParams(params);
              next.set("mode", "video");
              next.set("video", value.id);
              next.delete("animate");
              setParams(next);
              onQueueOpenChange(false);
            }}
          />
        </SheetContent>
      </Sheet>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-360 px-4 pb-10 pt-4 sm:px-6">
          {error && (
            <p
              role="alert"
              className="mb-3 rounded-xl border border-danger/30 bg-danger/5 px-3 py-2 text-[12.5px] text-danger"
            >
              {error}
            </p>
          )}
          <div className="mb-3 flex gap-1 lg:hidden">
            {(["create", "results"] as const).map((view) => (
              <Button
                key={view}
                size="sm"
                variant={mobileView === view ? "secondary" : "ghost"}
                onClick={() => setMobileView(view)}
              >
                {t(`studio.${view}`)}
              </Button>
            ))}
          </div>
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,340px)_minmax(0,1fr)] xl:grid-cols-[300px_minmax(0,1fr)_220px] xl:gap-5">
            <form
              className={cn(
                "space-y-3 lg:sticky lg:top-3 lg:block",
                mobileView === "results" && "hidden",
              )}
              onSubmit={(event) => {
                event.preventDefault();
                if (canRun) void start();
              }}
            >
              {/* Prompt */}
              <section className="rounded-2xl border border-border/70 bg-card p-3.5 shadow-sm">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <label
                    htmlFor="studio-prompt"
                    className="text-[13px] font-medium text-foreground"
                  >
                    {t("images.prompt")}
                  </label>
                  <span className="text-[10.5px] tabular-nums text-muted-foreground">
                    {formatNumber(draft.prompt.length)} / {formatNumber(4000)}
                  </span>
                </div>
                <textarea
                  dir={textDirection(draft.prompt)}
                  id="studio-prompt"
                  className={cn(
                    field,
                    "min-h-24 resize-y bg-background/60 leading-relaxed",
                  )}
                  maxLength={4000}
                  value={draft.prompt}
                  disabled={readingReferences}
                  placeholder={t("images.promptPlaceholder")}
                  onChange={(event) => patch({ prompt: event.target.value })}
                  onKeyDown={(event) => {
                    if (
                      (event.metaKey || event.ctrlKey) &&
                      event.key === "Enter" &&
                      canRun
                    ) {
                      event.preventDefault();
                      void start();
                    }
                  }}
                />
                <div className="mt-2">
                  <PromptEnhancer
                    prompt={draft.prompt}
                    disabled={busy || readingReferences}
                    onApply={(prompt) => patch({ prompt })}
                    onBusyChange={setEnhancingPrompt}
                  />
                </div>
                {history.length > 0 && (
                  <select
                    aria-label={t("images.recentPrompts")}
                    className={cn(field, "mt-2 h-8 py-0 text-xs")}
                    value=""
                    disabled={readingReferences}
                    onChange={(event) => {
                      const value = history.find(
                        (row) => row.id === event.target.value,
                      );
                      if (value) patch({ prompt: value.prompt });
                    }}
                  >
                    <option value="">{t("images.choosePrompt")}</option>
                    {history.map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.prompt.slice(0, 80)}
                      </option>
                    ))}
                  </select>
                )}
              </section>

              {/* Source */}
              <section className="rounded-2xl border border-border/70 bg-card p-3.5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[13px] font-medium text-foreground">
                    {t("images.generationMode")}
                  </span>
                  <div className="flex items-center rounded-lg bg-secondary/70 p-0.5">
                    <button
                      type="button"
                      aria-pressed={!draft.imageMode && !draft.referenceMode}
                      disabled={readingReferences}
                      onClick={() =>
                        patch({ imageMode: false, referenceMode: false })
                      }
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11.5px] transition-colors disabled:opacity-50",
                        !draft.imageMode && !draft.referenceMode
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      <Type className="size-3.5" />
                      {t("images.fromText")}
                    </button>
                    <button
                      type="button"
                      aria-pressed={draft.imageMode}
                      disabled={!model?.img2img}
                      onClick={() =>
                        patch({ imageMode: true, referenceMode: false })
                      }
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11.5px] transition-colors disabled:opacity-50",
                        draft.imageMode
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      <ImagePlus className="size-3.5" />
                      {t("images.fromImage")}
                    </button>
                    <button
                      type="button"
                      aria-pressed={!!draft.referenceMode}
                      disabled={readingReferences || !model?.multi_reference}
                      onClick={() =>
                        patch({
                          referenceMode: true,
                          imageMode: false,
                          inpaint: false,
                        })
                      }
                      className={cn(
                        "rounded-md px-2.5 py-1 text-[11.5px] disabled:opacity-50",
                        draft.referenceMode
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground",
                      )}
                    >
                      {t("images.references")}
                    </button>
                  </div>
                </div>
                {draft.referenceMode && (
                  <ReferenceImages
                    value={draft.references || []}
                    onChange={(references) => patch({ references })}
                    disabled={installing || restoring || deleting}
                    reading={readingReferences}
                    onReading={setReadingReferences}
                    onError={setError}
                    history={history}
                  />
                )}
                {!model?.multi_reference && !draft.imageMode && (
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    {t("images.referencesChooseModel")}
                  </p>
                )}
                {draft.imageMode && !draft.referenceMode && (
                  <div className="mt-3 space-y-2.5 border-t border-border/60 pt-3">
                    <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-border/80 bg-background/40 px-3 py-2.5 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground">
                      <ImagePlus className="size-3.5" />
                      <span className="truncate">
                        {t("images.sourceImage")}
                      </span>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        className="sr-only"
                        disabled={installing || restoring || deleting}
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          event.target.value = "";
                          if (!file) return;
                          const version = ++sourceRead.current;
                          sourceReader.current?.abort();
                          setReadingSource(false);
                          if (file.size > 20 * 1024 * 1024) {
                            setError(t("images.sourceTooLarge"));
                            return;
                          }
                          setError(null);
                          setReadingSource(true);
                          const reader = new FileReader();
                          sourceReader.current = reader;
                          reader.onload = () => {
                            if (
                              !mounted.current ||
                              sourceRead.current !== version
                            )
                              return;
                            setSourceData(String(reader.result));
                            setMaskData(null);
                            patch({
                              sourceGenerationId: "",
                              maskGenerationId: "",
                            });
                            setReadingSource(false);
                          };
                          reader.onerror = () => {
                            if (
                              mounted.current &&
                              sourceRead.current === version
                            ) {
                              setError(t("images.sourceFailed"));
                              setReadingSource(false);
                            }
                          };
                          reader.onabort = () => {
                            if (
                              mounted.current &&
                              sourceRead.current === version
                            )
                              setReadingSource(false);
                          };
                          reader.readAsDataURL(file);
                        }}
                      />
                    </label>
                    {(sourceData || draft.sourceGenerationId) && (
                      <div className="flex items-center gap-2 rounded-lg border border-border/60 bg-background/40 p-2">
                        <StudioImage
                          alt={t("images.sourceImage")}
                          className="size-11 shrink-0 rounded-md border border-border object-cover"
                          src={
                            sourceData
                              ? sourceData
                              : `/api/images/generations/${encodeURIComponent(draft.sourceGenerationId)}/image?variant=${draft.sourceVariant}`
                          }
                        />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[11px] text-muted-foreground">
                            {t("images.sourceImage")}
                          </p>
                          <Button
                            type="button"
                            variant="ghost"
                            size="xs"
                            className="-ms-1.5 mt-0.5"
                            onClick={() => {
                              sourceRead.current++;
                              setReadingSource(false);
                              setSourceData(null);
                              setMaskData(null);
                              patch({
                                sourceGenerationId: "",
                                maskGenerationId: "",
                              });
                            }}
                          >
                            {t("images.removeSource")}
                          </Button>
                        </div>
                      </div>
                    )}
                    {selected && (
                      <Button
                        type="button"
                        variant="outline"
                        size="xs"
                        className="w-full"
                        onClick={() => {
                          sourceRead.current++;
                          setReadingSource(false);
                          setSourceData(null);
                          setMaskData(null);
                          patch({
                            sourceGenerationId: selected.id,
                            sourceVariant: "original",
                            maskGenerationId: "",
                          });
                        }}
                      >
                        {t("images.useSelectedImage")}
                      </Button>
                    )}
                    {sourceUrl && (
                      <label className="flex items-center gap-2 text-xs text-foreground">
                        <input
                          className="accent-primary"
                          type="checkbox"
                          checked={draft.inpaint}
                          disabled={!model?.inpainting}
                          onChange={(event) =>
                            patch({
                              inpaint: event.target.checked,
                              ...(event.target.checked && !draft.inpaint
                                ? { strength: 1 }
                                : {}),
                            })
                          }
                        />
                        {t("images.inpaint")}
                      </label>
                    )}
                    {draft.inpaint && sourceUrl && (
                      <div className="overflow-hidden rounded-xl border border-border/70">
                        <MaskEditor
                          width={draft.width}
                          height={draft.height}
                          key={sourceUrl}
                          image={sourceUrl}
                          value={
                            maskData ||
                            (draft.maskGenerationId
                              ? `/api/images/generations/${encodeURIComponent(draft.maskGenerationId)}/image?variant=mask`
                              : null)
                          }
                          disabled={readingReferences}
                          onChange={(value) => {
                            setMaskData(value);
                            patch({ maskGenerationId: "" });
                          }}
                        />
                      </div>
                    )}
                    <div className="space-y-1 border-t border-border/60 pt-2.5">
                      <div className="flex justify-between text-[11px] text-muted-foreground">
                        <span>{t("images.changeStrength")}</span>
                        <span className="tabular-nums text-foreground">
                          {Math.round(draft.strength * 100)}%
                        </span>
                      </div>
                      <input
                        id="img2img-strength"
                        type="range"
                        className="h-1.5 w-full accent-primary"
                        min="0.1"
                        max="1"
                        step="0.05"
                        value={draft.strength}
                        onChange={(event) =>
                          patch({ strength: Number(event.target.value) })
                        }
                      />
                      {Math.floor(draft.steps * draft.strength) < 1 && (
                        <p role="alert" className="text-[11px] text-danger">
                          {t("images.strengthSteps")}
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </section>

              {/* Settings */}
              <section className="space-y-3 rounded-2xl border border-border/70 bg-card p-3.5 shadow-sm">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11.5px] font-medium text-muted-foreground">
                      {t("images.model")}
                    </span>
                    {model && (
                      <span
                        className={cn(
                          "inline-flex items-center gap-1.5 text-[10px] text-muted-foreground",
                          modelReady && "text-foreground/70",
                        )}
                      >
                        <span
                          className={cn(
                            "size-1.5 rounded-full",
                            modelReady
                              ? "bg-emerald-500"
                              : "bg-muted-foreground/40",
                          )}
                        />
                        {t(
                          modelReady
                            ? "images.ready"
                            : model.installed
                              ? "images.backendUnavailable"
                              : "images.notInstalled",
                        )}
                      </span>
                    )}
                  </div>
                  <div className="flex gap-1.5">
                    <select
                      className={cn(field, "h-9 py-0 text-xs")}
                      disabled={!config?.models.length}
                      value={draft.model}
                      onChange={(event) => {
                        const value = config?.models.find(
                          (row) => row.id === event.target.value,
                        );
                        if (value)
                          patch({
                            model: value.id,
                            ...value.defaults,
                            referenceMode:
                              !!value.multi_reference && !!draft.referenceMode,
                            inpaint: !!value.inpainting && draft.inpaint,
                            imageMode: !!value.img2img && draft.imageMode,
                          });
                      }}
                    >
                      {!model && draft.model && (
                        <option value={draft.model} disabled>
                          {draft.model} · {t("images.backendUnavailable")}
                        </option>
                      )}
                      {config?.models.map((value) => (
                        <option key={value.id} value={value.id}>
                          {value.title}
                        </option>
                      ))}
                    </select>
                    {model && (!model.installed || !config?.module_enabled) && (
                      <Button
                        type="button"
                        variant="outline"
                        size="icon"
                        aria-label={t("images.install")}
                        title={t("images.install")}
                        disabled={installing || busy}
                        onClick={() => void install()}
                      >
                        {installing ? (
                          <Loader2 className="size-4 animate-spin" />
                        ) : (
                          <Download className="size-4" />
                        )}
                      </Button>
                    )}
                  </div>
                  {!model && draft.model && (
                    <p
                      role="status"
                      className="text-[11px] leading-relaxed text-muted-foreground"
                    >
                      {t("images.selectedModelUnavailable")}
                    </p>
                  )}
                  {model?.backend && (
                    <details className="text-[11px] text-muted-foreground">
                      <summary className="cursor-pointer">
                        {t("studio.modelDetails")}
                      </summary>
                      <p className="mt-1">
                        {t("images.backend")}:{" "}
                        {
                          {
                            ollama: "Ollama",
                            mlx: "MLX",
                            diffusers: "Diffusers",
                          }[model.backend]
                        }
                      </p>
                    </details>
                  )}
                  {model?.unavailable_reason && (
                    <p
                      role="status"
                      className="text-[11px] leading-relaxed text-muted-foreground"
                    >
                      {errorText(model.unavailable_reason)}
                    </p>
                  )}
                  {config && !config.models.length && (
                    <p className="text-[11px] leading-relaxed text-muted-foreground">
                      {t("images.unavailable")}
                    </p>
                  )}
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-medium text-muted-foreground">
                      {t("images.dimensions")}
                    </span>
                    <span className="tabular-nums text-muted-foreground">
                      {draft.width} × {draft.height}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-1.5">
                    {(["square", "portrait", "landscape"] as const).map(
                      (kind) => {
                        const { width, height } = model
                          ? dimensionPreset(model, kind)
                          : initial;
                        const chosen =
                          draft.width === width && draft.height === height;
                        const Icon =
                          kind === "square"
                            ? Square
                            : kind === "portrait"
                              ? RectangleVertical
                              : RectangleHorizontal;
                        return (
                          <button
                            key={kind}
                            type="button"
                            aria-pressed={chosen}
                            disabled={!model}
                            className={cn(
                              "relative flex min-h-9 items-center justify-center gap-1.5 rounded-lg border text-[11px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                              chosen
                                ? "border-primary/50 bg-primary/5 text-foreground"
                                : "border-border/70 text-muted-foreground hover:border-border hover:bg-secondary/50",
                            )}
                            onClick={() => patch({ width, height })}
                          >
                            <Icon className="size-3.5" strokeWidth={1.6} />
                            {t(`images.${kind}`)}
                            {chosen && (
                              <Check className="absolute end-1 top-1 size-2.5 text-primary" />
                            )}
                          </button>
                        );
                      },
                    )}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {(["width", "height"] as const).map((key) => (
                      <label
                        key={key}
                        className="block space-y-1 text-[10.5px] text-muted-foreground"
                      >
                        <span>{t(`images.${key}`)}</span>
                        <input
                          className={cn(field, "h-9 py-0 text-xs tabular-nums")}
                          type="number"
                          min={model?.min_dimension}
                          max={model?.max_dimension}
                          step={model?.dimension_step}
                          disabled={!model}
                          value={Number.isFinite(draft[key]) ? draft[key] : ""}
                          onChange={(event) =>
                            patch({ [key]: event.target.valueAsNumber })
                          }
                        />
                      </label>
                    ))}
                  </div>
                </div>

                <label className="block space-y-1.5">
                  <span className="text-[11.5px] font-medium text-muted-foreground">
                    {t("images.enhancement")}
                  </span>
                  <select
                    className={cn(field, "h-9 py-0 text-xs")}
                    disabled={!model}
                    value={draft.upscaler}
                    onChange={(event) =>
                      patch({
                        upscaler: event.target
                          .value as ImageOptions["upscaler"],
                      })
                    }
                  >
                    {model?.upscalers.map((value) => (
                      <option key={value} value={value}>
                        {value === "none"
                          ? t("images.originalOnly")
                          : value === "span"
                            ? "SPAN 4×"
                            : "RealESRGAN 4×"}
                      </option>
                    ))}
                  </select>
                </label>

                <details className="group/advanced overflow-hidden rounded-xl border border-border/60 bg-background/40">
                  <summary className="flex cursor-pointer list-none items-center gap-2 px-2.5 py-2 text-[11.5px] text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                    <SlidersHorizontal className="size-3.5" />
                    <span className="flex-1">{t("images.advanced")}</span>
                    <span className="text-[10px] tabular-nums">
                      {draft.steps} ·{" "}
                      {draft.random ? t("images.randomSeed") : draft.seed}
                    </span>
                    <ChevronDown className="size-3.5 transition-transform group-open/advanced:rotate-180" />
                  </summary>
                  <fieldset
                    disabled={!model}
                    className="space-y-2 border-t border-border/60 px-2.5 py-2.5"
                  >
                    <label className="block space-y-1 text-[10.5px] text-muted-foreground">
                      <span>{t("images.steps")}</span>
                      <input
                        className={cn(field, "h-9 py-0 text-xs tabular-nums")}
                        type="number"
                        min={model?.min_steps}
                        max={model?.max_steps}
                        value={Number.isFinite(draft.steps) ? draft.steps : ""}
                        onChange={(event) =>
                          patch({ steps: event.target.valueAsNumber })
                        }
                      />
                    </label>
                    <label className="flex items-center gap-2 text-[11px] text-foreground">
                      <input
                        className="accent-primary"
                        type="checkbox"
                        checked={draft.random}
                        onChange={(event) =>
                          patch({ random: event.target.checked })
                        }
                      />
                      {t("images.randomSeed")}
                    </label>
                    <div className="flex gap-1.5">
                      <input
                        className={cn(
                          field,
                          "h-9 py-0 font-mono text-xs tabular-nums",
                        )}
                        type="text"
                        inputMode="numeric"
                        aria-label={t("images.seed")}
                        disabled={draft.random}
                        value={draft.seed}
                        onChange={(event) =>
                          patch({ seed: event.target.value })
                        }
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="icon"
                        aria-label={t("images.randomSeed")}
                        onClick={() =>
                          patch({
                            random: false,
                            seed: String(
                              crypto.getRandomValues(new Uint32Array(1))[0],
                            ),
                          })
                        }
                      >
                        <Shuffle className="size-4" />
                      </Button>
                    </div>
                  </fieldset>
                </details>
              </section>

              <div className="sticky bottom-2 z-10 rounded-xl border border-border/70 bg-card/95 p-2.5 shadow-lg backdrop-blur">
                {invalid && (
                  <p
                    role="alert"
                    className="mb-2 text-[11px] leading-relaxed text-danger"
                  >
                    {invalid}
                  </p>
                )}
                <label className="mb-2 flex items-center justify-between gap-2 text-xs">
                  {t("images.batchCount")}
                  <select
                    className={cn(field, "w-20 py-1")}
                    value={batchCount}
                    onChange={(event) =>
                      setBatchCount(Number(event.target.value))
                    }
                  >
                    {[1, 2, 3, 4].map((count) => (
                      <option key={count} value={count}>
                        {count}
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  type="submit"
                  className="h-10 w-full shadow-sm"
                  disabled={!canRun}
                >
                  <Sparkles className="size-4" />
                  {t(busy ? "images.addToQueue" : "images.generate")}
                </Button>
                <p className="mt-2 text-[10px] text-muted-foreground">
                  {t("images.batchHint")}
                </p>
                <p className="mt-1 text-center text-[10px] text-muted-foreground">
                  ⌘ / Ctrl + Enter
                </p>
              </div>
            </form>

            <div
              className={cn(
                "min-w-0 space-y-3 lg:block",
                mobileView === "create" && "hidden",
              )}
            >
              <section className="overflow-hidden rounded-2xl border border-border/70 bg-card shadow-sm">
                <div className="flex flex-wrap items-center gap-2 border-b border-border/60 px-3.5 py-2.5">
                  <span className="text-[13px] font-medium text-foreground">
                    {t("images.preview")}
                  </span>
                  <span className="rounded-md bg-secondary px-1.5 py-0.5 text-[10px] tabular-nums text-muted-foreground">
                    {selected
                      ? `${selected.width} × ${selected.height}`
                      : `${draft.width} × ${draft.height}`}
                  </span>
                  {selected && (
                    <div className="ms-auto flex items-center gap-1.5">
                      <div className="flex items-center rounded-lg bg-secondary/70 p-0.5">
                        {(["original", "enhanced", "compare"] as const).map(
                          (value) => (
                            <button
                              key={value}
                              type="button"
                              aria-pressed={mode === value}
                              onClick={() => setMode(value)}
                              className={cn(
                                "rounded-md px-2.5 py-1 text-[11px] transition-colors",
                                mode === value
                                  ? "bg-background text-foreground shadow-sm"
                                  : "text-muted-foreground hover:text-foreground",
                              )}
                            >
                              {t(`images.${value}`)}
                            </button>
                          ),
                        )}
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        aria-label={t("images.zoom")}
                        title={t("images.zoom")}
                        onClick={(event) =>
                          openViewer(
                            [
                              {
                                src: displayed,
                                originalSrc: selected.original_url,
                                filename: `image-${selected.id.slice(0, 8)}.png`,
                              },
                            ],
                            0,
                            event.currentTarget,
                          )
                        }
                      >
                        <Expand />
                      </Button>
                      <Button
                        asChild
                        variant="ghost"
                        size="icon-sm"
                        aria-label={t("images.download")}
                        title={t("images.download")}
                      >
                        <a
                          href={`${mode === "original" ? selected.original_url : selected.image_url}${mode === "original" ? "&" : "?"}download=true`}
                          download
                        >
                          <Download />
                        </a>
                      </Button>
                    </div>
                  )}
                </div>

                {(busy || installing || status) && (
                  <div
                    className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border/60 bg-secondary/20 px-3.5 py-2 text-[11.5px]"
                    role="status"
                    aria-live="polite"
                  >
                    {(busy || installing) && (
                      <Loader2 className="size-3.5 animate-spin text-primary" />
                    )}
                    <span className="min-w-0 flex-1 break-words text-muted-foreground">
                      {jobText(currentJob?.message ?? "") ||
                        (busy ? t("images.preparing") : status)}
                    </span>
                    {busy && (
                      <span className="tabular-nums text-muted-foreground">
                        {elapsed}s
                      </span>
                    )}
                    {progress.total > 0 && busy && (
                      <div className="flex w-full items-center gap-2">
                        <progress
                          className="h-1 w-full"
                          max={progress.total}
                          value={progress.done}
                        />
                        <span className="shrink-0 tabular-nums text-muted-foreground">
                          {progress.done}/{progress.total}
                        </span>
                      </div>
                    )}
                  </div>
                )}

                {selected ? (
                  <>
                    <div
                      className="relative mx-auto w-full bg-secondary/20"
                      style={{
                        aspectRatio: `${selected.width}/${selected.height}`,
                        maxHeight: "min(58dvh, 680px)",
                      }}
                    >
                      <StudioImage
                        src={displayed}
                        alt={selected.prompt}
                        className="h-full w-full object-contain"
                        style={{ maxHeight: "min(58dvh, 680px)" }}
                      />
                      {mode === "compare" && (
                        <div
                          className="pointer-events-none absolute inset-0"
                          style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
                        >
                          <StudioImage
                            src={selected.original_url}
                            alt=""
                            className="h-full w-full object-contain"
                          />
                        </div>
                      )}
                      {mode === "compare" && (
                        <div
                          aria-hidden
                          className="pointer-events-none absolute inset-y-0 w-px bg-white/80 shadow-[0_0_0_1px_#0003]"
                          style={{ left: `${split}%` }}
                        />
                      )}
                    </div>
                    {mode === "compare" && (
                      <div dir="ltr" className="space-y-1 px-3.5 py-2.5">
                        <input
                          className="image-compare-slider"
                          style={
                            {
                              "--compare-position": `${split}%`,
                            } as CSSProperties
                          }
                          type="range"
                          min={0}
                          max={100}
                          value={split}
                          aria-label={t("images.compare")}
                          onChange={(event) =>
                            setSplit(Number(event.target.value))
                          }
                        />
                        <div className="flex justify-between text-[10px] text-muted-foreground">
                          <span>{t("images.original")}</span>
                          <span>{t("images.enhanced")}</span>
                        </div>
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-2 border-t border-border/60 px-3.5 py-2.5">
                      <details className="group/result min-w-0 flex-1">
                        <summary className="flex cursor-pointer list-none items-center gap-2 text-[11.5px] text-muted-foreground transition-colors hover:text-foreground [&::-webkit-details-marker]:hidden">
                          <span className="flex-1 truncate">
                            {t("images.details")}
                          </span>
                          <span className="tabular-nums">
                            {Math.round(selected.elapsed_seconds)}s
                          </span>
                          <ChevronDown className="size-3.5 transition-transform group-open/result:rotate-180" />
                        </summary>
                        <p className="my-2.5 whitespace-pre-wrap break-words text-[11.5px] leading-relaxed text-muted-foreground">
                          {selected.prompt}
                        </p>
                        <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] text-muted-foreground sm:grid-cols-4">
                          <div>
                            <dt>{t("images.model")}</dt>
                            <dd className="truncate text-foreground">
                              {config?.models.find(
                                (m) => m.id === selected.model,
                              )?.title || selected.model}
                            </dd>
                          </div>
                          <div>
                            <dt>{t("images.seed")}</dt>
                            <dd className="text-foreground">{selected.seed}</dd>
                          </div>
                          <div>
                            <dt>{t("images.dimensions")}</dt>
                            <dd>
                              {selected.parameters.width} ×{" "}
                              {selected.parameters.height} → {selected.width} ×{" "}
                              {selected.height}
                            </dd>
                          </div>
                          <div>
                            <dt>{t("images.steps")}</dt>
                            <dd>
                              {selected.parameters.steps} ·{" "}
                              {selected.parameters.upscaler}
                            </dd>
                          </div>
                        </dl>
                      </details>
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={!canStart(inputFor(selected))}
                          onClick={() => void start(inputFor(selected))}
                          title={t("images.rerun")}
                        >
                          <RotateCcw className="size-3.5" />
                          <span className="hidden sm:inline">
                            {t("images.rerun")}
                          </span>
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={!canStart(inputFor(selected, true))}
                          onClick={() => void start(inputFor(selected, true))}
                          title={t("images.variation")}
                        >
                          <Shuffle className="size-3.5" />
                          <span className="hidden sm:inline">
                            {t("images.variation")}
                          </span>
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={busy || installing || deleting}
                          onClick={() => void deleteSelected()}
                          title={t("images.deleteGeneration")}
                        >
                          <Trash2 className="size-3.5" />
                          <span className="sr-only">
                            {t("images.deleteGeneration")}
                          </span>
                        </Button>
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="flex min-h-[min(44dvh,360px)] flex-col items-center justify-center gap-4 bg-secondary/10 px-5 py-12 text-center">
                    <div className="flex size-14 items-center justify-center rounded-2xl border border-primary/15 bg-gradient-to-br from-primary/15 to-transparent text-primary">
                      {busy ? (
                        <Loader2 className="size-6 animate-spin" />
                      ) : (
                        <Sparkles className="size-6" strokeWidth={1.4} />
                      )}
                    </div>
                    <div className="max-w-sm space-y-1.5">
                      <h2 className="text-[15px] font-medium tracking-tight text-foreground">
                        {t(
                          busy
                            ? "images.generatingTitle"
                            : "images.canvasTitle",
                        )}
                      </h2>
                      <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                        {t("images.emptyCanvas")}
                      </p>
                    </div>
                    {!busy && (
                      <div className="flex flex-wrap items-center justify-center gap-1.5">
                        <span className="text-[10px] text-muted-foreground">
                          {t("images.tryPrompt")}
                        </span>
                        {["photo", "illustration", "design"].map((kind) => (
                          <button
                            key={kind}
                            type="button"
                            className="rounded-full border border-border/70 bg-background px-2.5 py-1 text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                            onClick={() => {
                              patch({ prompt: t(`images.example.${kind}`) });
                              document.getElementById("studio-prompt")?.focus();
                            }}
                          >
                            {t(`images.style.${kind}`)}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </section>

              <div className="xl:hidden">{recentImages}</div>
            </div>
            <aside className="hidden max-h-[75dvh] overflow-y-auto xl:block">
              {recentImages}
            </aside>
          </div>
        </div>
      </div>
    </div>
  );
}

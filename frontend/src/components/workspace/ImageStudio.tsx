import { useEffect, useRef, useState, type CSSProperties } from "react";
import "./image-compare-slider.css";
import { useSearchParams } from "react-router-dom";
import {
  Download,
  Expand,
  Loader2,
  Shuffle,
  Sparkles,
  Square,
  RotateCcw,
  ChevronDown,
  SlidersHorizontal,
  RectangleVertical,
  RectangleHorizontal,
  Check,
} from "lucide-react";
import {
  imagesClient,
  type ImageConfig,
  type ImageGeneration,
  type ImageOptions,
  type GenerationInput,
} from "@/api/imagesClient";
import { installModuleModels, toggleModule } from "@/api/client";
import { MaskEditor } from "./MaskEditor";
import { PromptEnhancer } from "./PromptEnhancer";
import { ImagesSection } from "./ImagesSection";
import { useImageViewerStore } from "@/store/imageViewerStore";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

const field =
  "w-full min-w-0 rounded-lg border border-border/70 bg-background/70 px-3 py-2.5 text-[13px] outline-none transition-colors focus:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring/30 disabled:opacity-50";
const draftKey = "realopen-ai-image-studio";
interface Draft extends ImageOptions {
  prompt: string;
  model: string;
  random: boolean;
  seed: string;
  imageMode: boolean;
  inpaint: boolean;
  maskGenerationId: string;
  strength: number;
  sourceGenerationId: string;
  sourceVariant: "original" | "source";
}
const initial: Draft = {
  prompt: "",
  model: "",
  width: 768,
  height: 768,
  steps: 9,
  upscaler: "span",
  random: true,
  seed: "42",
  imageMode: false,
  inpaint: false,
  maskGenerationId: "",
  strength: 0.6,
  sourceGenerationId: "",
  sourceVariant: "original",
};
function savedDraft(): Draft {
  try {
    const value = JSON.parse(localStorage.getItem(draftKey) || "null");
    return value && typeof value.prompt === "string"
      ? { ...initial, ...value }
      : initial;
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
    imageMode: !!value.source_url,
    inpaint: !!value.mask_url,
    maskGenerationId: value.mask_url ? value.id : "",
    strength: value.parameters.strength ?? 0.6,
    sourceGenerationId: value.source_url ? value.id : "",
    sourceVariant: "source",
  };
}

export function ImageStudio() {
  const [params, setParams] = useSearchParams();
  const t = useT();
  const library = params.get("tab") === "library";
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 px-6 pt-4 lg:px-10">
        <div
          className="mx-auto flex max-w-300 gap-1 border-b border-border/60 pb-3"
          role="tablist"
          aria-label={t("lens.title")}
        >
          {["create", "library"].map((tab) => (
            <button
              key={tab}
              type="button"
              role="tab"
              id={`images-${tab}-tab`}
              aria-controls={`images-${tab}-panel`}
              aria-selected={(library ? "library" : "create") === tab}
              tabIndex={(library ? "library" : "create") === tab ? 0 : -1}
              onKeyDown={(event) => {
                if (
                  !["ArrowLeft", "ArrowRight", "Home", "End"].includes(
                    event.key,
                  )
                )
                  return;
                event.preventDefault();
                const target =
                  event.key === "Home"
                    ? "create"
                    : event.key === "End"
                      ? "library"
                      : tab === "create"
                        ? "library"
                        : "create";
                const next = new URLSearchParams(params);
                next.set("tab", target);
                setParams(next);
                document.getElementById(`images-${target}-tab`)?.focus();
              }}
              className={cn(
                "inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                (library ? "library" : "create") === tab
                  ? "bg-secondary text-foreground shadow-sm"
                  : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
              )}
              onClick={() => {
                const next = new URLSearchParams(params);
                next.set("tab", tab);
                setParams(next);
              }}
            >
              {t(`images.${tab}`)}
            </button>
          ))}
        </div>
      </div>
      <div
        id="images-create-panel"
        role="tabpanel"
        aria-labelledby="images-create-tab"
        hidden={library}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        <CreateImages />
      </div>
      {library && (
        <div
          id="images-library-panel"
          role="tabpanel"
          aria-labelledby="images-library-tab"
          className="min-h-0 flex-1"
        >
          <ImagesSection />
        </div>
      )}
    </div>
  );
}

function CreateImages() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const openViewer = useImageViewerStore((s) => s.open);
  const [draft, setDraft] = useState<Draft>(savedDraft);
  const [maskData, setMaskData] = useState<string | null>(null);
  const [sourceData, setSourceData] = useState<string | null>(null);
  const [readingSource, setReadingSource] = useState(false);
  const sourceRead = useRef(0);
  const [config, setConfig] = useState<ImageConfig | null>(null);
  const [history, setHistory] = useState<ImageGeneration[]>([]);
  const [more, setMore] = useState(false);
  const [selected, setSelected] = useState<ImageGeneration | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [enhancingPrompt, setEnhancingPrompt] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [status, setStatus] = useState("");
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [elapsed, setElapsed] = useState(0);
  const [mode, setMode] = useState<"original" | "enhanced" | "compare">(
    "enhanced",
  );
  const [split, setSplit] = useState(50);
  const active = useRef<AbortController | null>(null);
  const started = useRef(0);
  const mounted = useRef(true);
  const model = config?.models.find((m) => m.id === draft.model);
  const patch = (value: Partial<Draft>) =>
    setDraft((prev) => ({ ...prev, ...value }));
  useEffect(() => {
    try {
      localStorage.setItem(draftKey, JSON.stringify(draft));
    } catch {
      /* Draft persistence is optional. */
    }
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
        setHistory(recent.items);
        setMore(recent.more);
        setDraft((prev) => {
          const found = cfg.models.find((m) => m.id === prev.model);
          return found
            ? prev
            : cfg.models[0]
              ? { ...prev, model: cfg.models[0].id, ...cfg.models[0].defaults }
              : prev;
        });
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => {
      mounted.current = false;
      controller.abort();
      active.current?.abort();
    };
  }, []);
  const selectedId = params.get("generation");
  useEffect(() => {
    if (!selectedId || selected?.id === selectedId) return;
    const controller = new AbortController();
    void imagesClient
      .detail(selectedId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          setSelected(value);
          sourceRead.current++;
          setReadingSource(false);
          setSourceData(null);
          setMaskData(null);
          setDraft(fromGeneration(value));
          setMode("enhanced");
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [selectedId, selected?.id]);
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(
      () => setElapsed(Math.floor((Date.now() - started.current) / 1000)),
      1000,
    );
    return () => clearInterval(timer);
  }, [busy]);
  function choose(value: ImageGeneration) {
    if (busy) return;
    setSelected(value);
    sourceRead.current++;
    setReadingSource(false);
    setSourceData(null);
    setMaskData(null);
    setDraft(fromGeneration(value));
    setMode("enhanced");
    const next = new URLSearchParams(params);
    next.set("generation", value.id);
    next.set("tab", "create");
    setParams(next);
  }
  async function start(input?: GenerationInput) {
    if (busy || enhancingPrompt || readingSource || !model) return;
    const request = input ?? {
      prompt: draft.prompt.trim(),
      model: draft.model,
      seed: draft.random ? null : Number(draft.seed),
      ...(draft.imageMode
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
    const controller = new AbortController();
    active.current = controller;
    started.current = Date.now();
    setElapsed(0);
    setBusy(true);
    setError(null);
    setProgress({ done: 0, total: 0 });
    setStatus(t("images.preparing"));
    try {
      const value = await imagesClient.generate(
        request,
        (event) => {
          if (controller.signal.aborted) return;
          if (event.event === "status") {
            setStatus(event.message || "");
            setProgress({ done: 0, total: 0 });
          } else if (event.event === "progress") {
            setStatus(event.stage || "");
            setProgress({
              done: event.completed || 0,
              total: event.total || 0,
            });
          }
        },
        controller.signal,
      );
      if (controller.signal.aborted || !mounted.current) return;
      setHistory((prev) => [
        value,
        ...prev.filter((row) => row.id !== value.id),
      ]);
      setSelected(value);
      sourceRead.current++;
      setSourceData(null);
      setMaskData(null);
      setDraft({ ...fromGeneration(value), random: request.seed === null });
      setMode("enhanced");
      setStatus(t("images.saved"));
      const next = new URLSearchParams(window.location.search);
      next.set("generation", value.id);
      setParams(next, { replace: true });
    } catch (reason) {
      if (!mounted.current) return;
      if (controller.signal.aborted) setStatus(t("images.cancelled"));
      else
        setError(reason instanceof Error ? reason.message : t("images.failed"));
    } finally {
      if (active.current === controller) {
        active.current = null;
        if (mounted.current) setBusy(false);
      }
    }
  }
  async function install() {
    setInstalling(true);
    setError(null);
    try {
      if (!config?.module_enabled) {
        const enabled = await toggleModule("image_generation", true);
        if (!enabled) throw new Error(t("images.failed"));
      }
      let failure = "";
      const ok = await installModuleModels("image_generation", (event) => {
        if (event.event === "pull_error") failure = String(event.error);
        if (event.event === "pull_status") setStatus(String(event.status));
      });
      if (!ok || failure) throw new Error(failure || t("images.failed"));
      setConfig(await imagesClient.config());
      setStatus(t("images.ready"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("images.failed"));
    } finally {
      setInstalling(false);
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
    !!model?.installed &&
    !!config?.module_enabled &&
    !busy &&
    !installing &&
    !enhancingPrompt &&
    !readingSource &&
    (!draft.imageMode ||
      !draft.inpaint ||
      (!!model?.inpainting && !!(maskData || draft.maskGenerationId))) &&
    (!draft.imageMode ||
      (!!model?.img2img &&
        !!(sourceData || draft.sourceGenerationId) &&
        Math.floor(draft.steps * draft.strength) >= 1)) &&
    !invalid &&
    !!draft.prompt.trim();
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
    ...(value.mask_url ? { mask_generation_id: value.id } : {}),
    ...(value.source_url
      ? {
          source_generation_id: value.id,
          source_variant: "source" as const,
          strength: value.parameters.strength ?? 0.6,
        }
      : {}),
  });
  return (
    <div className="mx-auto max-w-300 px-4 py-5 sm:px-6 lg:px-10">
      {error && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-danger/30 bg-danger/5 p-3 text-sm text-danger"
        >
          {error}
        </p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-[320px_minmax(0,1fr)] xl:gap-7">
        <form
          className="overflow-hidden rounded-2xl border border-border/70 bg-card shadow-sm"
          onSubmit={(event) => {
            event.preventDefault();
            if (canRun) void start();
          }}
        >
          <div className="space-y-4 p-4 sm:p-5">
            <fieldset className="space-y-3" disabled={busy}>
              <legend className="mb-2 text-sm font-semibold">
                {t("images.generationMode")}
              </legend>
              <div className="flex gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant={!draft.imageMode ? "secondary" : "outline"}
                  aria-pressed={!draft.imageMode}
                  onClick={() => patch({ imageMode: false })}
                >
                  {t("images.fromText")}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant={draft.imageMode ? "secondary" : "outline"}
                  aria-pressed={draft.imageMode}
                  disabled={!model?.img2img}
                  onClick={() => patch({ imageMode: true })}
                >
                  {t("images.fromImage")}
                </Button>
              </div>
              {draft.imageMode && (
                <div className="space-y-3 rounded-xl border border-border p-3">
                  <label className="block space-y-2 text-xs font-medium">
                    <span>{t("images.sourceImage")}</span>
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className="block w-full text-xs file:mr-2 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-foreground"
                      onChange={(event) => {
                        const file = event.target.files?.[0];
                        event.target.value = "";
                        if (!file) return;
                        const version = ++sourceRead.current;
                        setReadingSource(false);
                        if (file.size > 20 * 1024 * 1024) {
                          setError(t("images.sourceTooLarge"));
                          return;
                        }
                        setError(null);
                        setReadingSource(true);
                        const reader = new FileReader();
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
                        reader.readAsDataURL(file);
                      }}
                    />
                  </label>
                  {(sourceData || draft.sourceGenerationId) && (
                    <>
                      {!draft.inpaint && (
                        <img
                          alt={t("images.sourceImage")}
                          className="max-h-44 w-full rounded-lg bg-background object-contain"
                          src={
                            sourceData
                              ? sourceData
                              : `/api/images/generations/${encodeURIComponent(draft.sourceGenerationId)}/image?variant=${draft.sourceVariant}`
                          }
                        />
                      )}
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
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
                    </>
                  )}
                  {selected && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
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
                    <>
                      <label className="flex items-center gap-2 text-xs font-medium">
                        <input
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
                      {draft.inpaint && (
                        <MaskEditor
                          key={sourceUrl}
                          image={sourceUrl}
                          value={
                            maskData ||
                            (draft.maskGenerationId
                              ? `/api/images/generations/${encodeURIComponent(draft.maskGenerationId)}/image?variant=mask`
                              : null)
                          }
                          disabled={busy}
                          onChange={(value) => {
                            setMaskData(value);
                            patch({ maskGenerationId: "" });
                          }}
                        />
                      )}
                    </>
                  )}
                  <label
                    htmlFor="img2img-strength"
                    className="flex justify-between text-xs font-medium"
                  >
                    <span>{t("images.changeStrength")}</span>
                    <span>{Math.round(draft.strength * 100)}%</span>
                  </label>
                  <input
                    id="img2img-strength"
                    type="range"
                    className="w-full accent-primary"
                    min="0.1"
                    max="1"
                    step="0.05"
                    value={draft.strength}
                    onChange={(event) =>
                      patch({ strength: Number(event.target.value) })
                    }
                  />
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    {t("images.strengthHelp")}
                  </p>
                  {Math.floor(draft.steps * draft.strength) < 1 && (
                    <p role="alert" className="text-xs text-danger">
                      {t("images.strengthSteps")}
                    </p>
                  )}
                </div>
              )}
            </fieldset>
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="studio-prompt" className="text-sm font-semibold">
                {t("images.prompt")}
              </label>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {draft.prompt.length.toLocaleString()} / 4,000
              </span>
            </div>
            <textarea
              id="studio-prompt"
              className={cn(field, "min-h-36 resize-y leading-relaxed")}
              maxLength={4000}
              value={draft.prompt}
              disabled={busy}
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
            <PromptEnhancer
              prompt={draft.prompt}
              disabled={busy}
              onApply={(prompt) => patch({ prompt })}
              onBusyChange={setEnhancingPrompt}
            />
            {history.length > 0 && (
              <label className="block space-y-1.5 text-xs text-muted-foreground">
                <span>{t("images.recentPrompts")}</span>
                <select
                  className={field}
                  value=""
                  disabled={busy}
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
              </label>
            )}
            <label className="block space-y-2">
              <span className="flex items-center justify-between gap-2 text-xs font-medium text-muted-foreground">
                <span>{t("images.model")}</span>
                {model && (
                  <span
                    className={cn(
                      "inline-flex items-center gap-1.5 text-[10px]",
                      model.installed
                        ? "text-foreground/70"
                        : "text-muted-foreground",
                    )}
                  >
                    <span
                      className={cn(
                        "size-1.5 rounded-full",
                        model.installed
                          ? "bg-emerald-500"
                          : "bg-muted-foreground/40",
                      )}
                    />
                    {t(
                      model.installed ? "images.ready" : "images.notInstalled",
                    )}
                  </span>
                )}
              </span>
              <select
                className={field}
                disabled={busy || !config?.models.length}
                value={draft.model}
                onChange={(event) => {
                  const value = config?.models.find(
                    (row) => row.id === event.target.value,
                  );
                  if (value) patch({ model: value.id, ...value.defaults });
                }}
              >
                {config?.models.map((value) => (
                  <option key={value.id} value={value.id}>
                    {value.title}
                  </option>
                ))}
              </select>
            </label>
            {config && !config.models.length && (
              <p className="text-xs leading-relaxed text-muted-foreground">
                {t("images.unavailable")}
              </p>
            )}
            {model && (!model.installed || !config?.module_enabled) && (
              <Button
                type="button"
                variant="outline"
                className="w-full"
                disabled={installing || busy}
                onClick={() => void install()}
              >
                {installing && <Loader2 className="size-4 animate-spin" />}
                {t("images.install")}
              </Button>
            )}
          </div>
          <fieldset
            disabled={busy || !model}
            className="space-y-5 border-t border-border/60 p-4 sm:p-5"
          >
            <div className="space-y-2.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-muted-foreground">
                  {t("images.dimensions")}
                </span>
                <span className="tabular-nums text-muted-foreground">
                  {draft.width} × {draft.height}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {(["square", "portrait", "landscape"] as const).map((kind) => {
                  const base = model?.defaults.width || 768;
                  const width =
                    kind === "landscape" ? (base <= 512 ? 768 : 1024) : base;
                  const height =
                    kind === "portrait" ? (base <= 512 ? 768 : 1024) : base;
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
                      className={cn(
                        "relative flex min-h-20 flex-col items-center justify-center gap-2 rounded-xl border text-[11px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                        chosen
                          ? "border-primary/50 bg-primary/5 text-foreground"
                          : "border-border/70 text-muted-foreground hover:border-border hover:bg-secondary/50",
                      )}
                      onClick={() => patch({ width, height })}
                    >
                      <Icon className="size-5" strokeWidth={1.5} />
                      {t(`images.${kind}`)}
                      {chosen && (
                        <Check className="absolute end-1.5 top-1.5 size-3 text-primary" />
                      )}
                    </button>
                  );
                })}
              </div>
              <div className="grid grid-cols-2 gap-3">
                {(["width", "height"] as const).map((key) => (
                  <label
                    key={key}
                    className="block space-y-1.5 text-[11px] text-muted-foreground"
                  >
                    <span>{t(`images.${key}`)}</span>
                    <input
                      className={cn(field, "tabular-nums")}
                      type="number"
                      min={model?.min_dimension}
                      max={model?.max_dimension}
                      step={model?.dimension_step}
                      value={draft[key]}
                      onChange={(event) =>
                        patch({ [key]: Number(event.target.value) })
                      }
                    />
                  </label>
                ))}
              </div>
            </div>
            <label className="block space-y-2 text-xs">
              <span className="font-medium text-muted-foreground">
                {t("images.enhancement")}
              </span>
              <select
                className={field}
                value={draft.upscaler}
                onChange={(event) =>
                  patch({
                    upscaler: event.target.value as ImageOptions["upscaler"],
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
              <span className="block text-[11px] leading-relaxed text-muted-foreground">
                {t("images.enhancementHelp")}
              </span>
            </label>
          </fieldset>
          <details className="group border-t border-border/60">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:px-5 [&::-webkit-details-marker]:hidden">
              <SlidersHorizontal className="size-3.5" />
              <span className="flex-1">{t("images.advanced")}</span>
              <span className="text-[10px] tabular-nums">
                {draft.steps} ·{" "}
                {draft.random ? t("images.randomSeed") : draft.seed}
              </span>
              <ChevronDown className="size-3.5 transition-transform group-open:rotate-180" />
            </summary>
            <fieldset
              disabled={busy || !model}
              className="space-y-4 px-4 pb-5 sm:px-5"
            >
              <label className="block space-y-1.5 text-xs text-muted-foreground">
                <span>{t("images.steps")}</span>
                <input
                  className={field}
                  type="number"
                  min={model?.min_steps}
                  max={model?.max_steps}
                  value={draft.steps}
                  onChange={(event) =>
                    patch({ steps: Number(event.target.value) })
                  }
                />
              </label>
              <div className="space-y-2">
                <label className="flex items-center gap-2 text-xs">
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
                <div className="flex gap-2">
                  <input
                    className={cn(field, "font-mono tabular-nums")}
                    type="text"
                    inputMode="numeric"
                    aria-label={t("images.seed")}
                    disabled={draft.random}
                    value={draft.seed}
                    onChange={(event) => patch({ seed: event.target.value })}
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
              </div>
            </fieldset>
          </details>
          <div className="space-y-3 border-t border-border/60 bg-secondary/20 p-4 sm:p-5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-muted-foreground">
                {t("images.output")}
              </span>
              <span className="font-medium tabular-nums">
                {draft.width * (draft.upscaler === "none" ? 1 : 4)} ×{" "}
                {draft.height * (draft.upscaler === "none" ? 1 : 4)}
              </span>
            </div>
            {invalid && (
              <p role="alert" className="text-xs leading-relaxed text-danger">
                {invalid}
              </p>
            )}
            {busy ? (
              <Button
                type="button"
                variant="outline"
                className="h-11 w-full"
                onClick={() => active.current?.abort()}
              >
                <Square className="size-3" />
                {t("images.cancel")}
              </Button>
            ) : (
              <Button
                type="submit"
                className="h-11 w-full shadow-sm"
                disabled={!canRun}
              >
                <Sparkles className="size-4" />
                {t("images.generate")}
              </Button>
            )}
            <p className="text-center text-[10px] text-muted-foreground">
              ⌘ / Ctrl + Enter
            </p>
          </div>
        </form>
        <div className="min-w-0 space-y-4">
          {(busy || installing || status) && (
            <div
              className="rounded-xl border border-border p-3 text-sm"
              role="status"
              aria-live="polite"
            >
              <div className="flex items-center gap-2">
                {(busy || installing) && (
                  <Loader2 className="size-4 animate-spin" />
                )}
                <span className="min-w-0 flex-1 break-words">{status}</span>
                {busy && (
                  <span className="text-xs tabular-nums">{elapsed}s</span>
                )}
              </div>
              {progress.total > 0 && busy && (
                <div className="mt-2 flex items-center gap-2">
                  <progress
                    className="h-1.5 w-full"
                    max={progress.total}
                    value={progress.done}
                  />
                  <span className="shrink-0 text-xs">
                    {progress.done}/{progress.total}
                  </span>
                </div>
              )}
            </div>
          )}
          <div className="overflow-hidden rounded-2xl border border-border/70 bg-card shadow-sm">
            <div className="flex items-center justify-between gap-3 border-b border-border/60 px-4 py-3">
              <h2 className="text-xs font-medium text-muted-foreground">
                {t("images.preview")}
              </h2>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {selected
                  ? `${selected.width} × ${selected.height}`
                  : `${draft.width} × ${draft.height}`}
              </span>
            </div>
            {selected ? (
              <>
                <div className="flex flex-wrap items-center gap-1 border-b border-border p-2">
                  {(["original", "enhanced", "compare"] as const).map(
                    (value) => (
                      <button
                        key={value}
                        type="button"
                        aria-pressed={mode === value}
                        className={cn(
                          "rounded-md px-3 py-1.5 text-xs",
                          mode === value
                            ? "bg-secondary text-foreground"
                            : "text-muted-foreground",
                        )}
                        onClick={() => setMode(value)}
                      >
                        {t(`images.${value}`)}
                      </button>
                    ),
                  )}
                </div>
                <div
                  className="relative mx-auto max-h-[65dvh] w-full bg-black/5"
                  style={{
                    aspectRatio: `${selected.width}/${selected.height}`,
                  }}
                >
                  <img
                    src={displayed}
                    alt={selected.prompt}
                    className="h-full max-h-[65dvh] w-full object-contain"
                  />
                  {mode === "compare" && (
                    <div
                      className="pointer-events-none absolute inset-0"
                      style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
                    >
                      <img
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
                  <div dir="ltr" className="space-y-1 px-4 py-3">
                    <input
                      className="image-compare-slider"
                      style={
                        { "--compare-position": `${split}%` } as CSSProperties
                      }
                      type="range"
                      min={0}
                      max={100}
                      value={split}
                      aria-label={t("images.compare")}
                      onChange={(event) => setSplit(Number(event.target.value))}
                    />
                    <div className="flex justify-between text-xs text-muted-foreground">
                      <span>{t("images.original")}</span>
                      <span>{t("images.enhanced")}</span>
                    </div>
                  </div>
                )}
                <div className="flex flex-wrap gap-2 border-t border-border p-3">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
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
                    <Expand className="size-4" />
                    {t("images.zoom")}
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <a
                      href={`${mode === "original" ? selected.original_url : selected.image_url}${mode === "original" ? "&" : "?"}download=true`}
                      download
                    >
                      <Download className="size-4" />
                      {t("images.download")}
                    </a>
                  </Button>
                </div>
              </>
            ) : (
              <div className="flex min-h-80 flex-col items-center justify-center gap-5 bg-secondary/10 px-6 py-12 text-center lg:min-h-[28rem]">
                <div className="flex size-16 items-center justify-center rounded-2xl border border-primary/10 bg-primary/5 text-primary/70">
                  {busy ? (
                    <Loader2 className="size-7 animate-spin" />
                  ) : (
                    <Sparkles className="size-7" strokeWidth={1.4} />
                  )}
                </div>
                <div className="max-w-xs space-y-2">
                  <h3 className="text-base font-medium tracking-tight">
                    {t(busy ? "images.generatingTitle" : "images.canvasTitle")}
                  </h3>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    {t("images.emptyCanvas")}
                  </p>
                </div>
                {!busy && (
                  <div className="space-y-2.5">
                    <p className="text-[10px] font-medium text-muted-foreground">
                      {t("images.tryPrompt")}
                    </p>
                    <div className="flex flex-wrap justify-center gap-2">
                      {["photo", "illustration", "design"].map((kind) => (
                        <button
                          key={kind}
                          type="button"
                          className="rounded-full border border-border/70 bg-background px-3 py-1.5 text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          onClick={() => {
                            patch({ prompt: t(`images.example.${kind}`) });
                            document.getElementById("studio-prompt")?.focus();
                          }}
                        >
                          {t(`images.style.${kind}`)}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
          {selected && (
            <div className="space-y-3 rounded-xl border border-border p-4">
              <details className="group/result">
                <summary className="flex cursor-pointer list-none items-center gap-2 text-xs font-medium [&::-webkit-details-marker]:hidden">
                  <span className="flex-1">{t("images.details")}</span>
                  <span className="text-[11px] tabular-nums text-muted-foreground">
                    {Math.round(selected.elapsed_seconds)}s
                  </span>
                  <ChevronDown className="size-3.5 text-muted-foreground transition-transform group-open/result:rotate-180" />
                </summary>
                <p className="my-3 whitespace-pre-wrap break-words text-xs leading-relaxed text-muted-foreground">
                  {selected.prompt}
                </p>
                <dl className="grid grid-cols-2 gap-2 text-xs text-muted-foreground">
                  <div>
                    <dt>{t("images.model")}</dt>
                    <dd className="break-all text-foreground">
                      {config?.models.find((m) => m.id === selected.model)
                        ?.title || selected.model}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("images.seed")}</dt>
                    <dd className="text-foreground">{selected.seed}</dd>
                  </div>
                  <div>
                    <dt>{t("images.dimensions")}</dt>
                    <dd>
                      {selected.parameters.width} × {selected.parameters.height}{" "}
                      → {selected.width} × {selected.height}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("images.steps")}</dt>
                    <dd>
                      {selected.parameters.steps} ·{" "}
                      {Math.round(selected.elapsed_seconds)}s ·{" "}
                      {selected.parameters.upscaler}
                    </dd>
                  </div>
                </dl>
              </details>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={
                    busy ||
                    !config?.models.some(
                      (m) => m.id === selected.model && m.installed,
                    )
                  }
                  onClick={() => void start(inputFor(selected))}
                >
                  <RotateCcw className="size-3.5" />
                  {t("images.rerun")}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={
                    busy ||
                    !config?.models.some(
                      (m) => m.id === selected.model && m.installed,
                    )
                  }
                  onClick={() => void start(inputFor(selected, true))}
                >
                  <Shuffle className="size-3.5" />
                  {t("images.variation")}
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
      <section className="mt-8 space-y-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">{t("images.history")}</h2>
          {history.length > 0 && (
            <span className="rounded-md bg-secondary px-1.5 py-0.5 text-[10px] tabular-nums text-muted-foreground">
              {history.length}
              {more ? "+" : ""}
            </span>
          )}
        </div>
        {!history.length && (
          <p className="text-sm text-muted-foreground">
            {t("images.emptyHistory")}
          </p>
        )}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {history.map((value) => (
            <button
              key={value.id}
              type="button"
              disabled={busy}
              title={value.prompt}
              aria-label={value.prompt}
              onClick={() => choose(value)}
              className={cn(
                "group overflow-hidden rounded-xl border bg-card text-start transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                selected?.id === value.id
                  ? "border-primary/60 ring-2 ring-primary/10"
                  : "border-border/70 hover:border-primary/30",
              )}
            >
              <img
                src={value.thumbnail_url}
                alt=""
                loading="lazy"
                className="aspect-4/3 w-full object-cover"
              />
              <span className="block truncate px-2 py-2 text-xs">
                {value.prompt}
              </span>
            </button>
          ))}
        </div>
        {more && (
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              void imagesClient
                .history(history.length)
                .then((value) => {
                  setHistory((prev) => [
                    ...prev,
                    ...value.items.filter(
                      (row) => !prev.some((old) => old.id === row.id),
                    ),
                  ]);
                  setMore(value.more);
                })
                .catch((reason) => setError(reason.message))
            }
          >
            {t("lens.loadMore")}
          </Button>
        )}
      </section>
    </div>
  );
}

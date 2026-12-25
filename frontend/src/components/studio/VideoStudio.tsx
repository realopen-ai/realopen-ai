import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { VideoCaptionControls } from "./VideoCaptionControls";
import { VideoCaptionPreview } from "./VideoCaptionPreview";
import { attachedCaptions, captionRangeError } from "@/lib/videoCaptions";
import { VideoDuration } from "./VideoDuration";
import { validVideoDuration, extensionMaximum } from "@/lib/videoDuration";
import { canExtendVideo } from "@/lib/videoContinuation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ChevronDown,
  SlidersHorizontal,
  Shuffle,
  Download,
  Film,
  Loader2,
  ListPlus,
  RefreshCw,
  Trash2,
  Upload,
  WandSparkles,
} from "lucide-react";
import {
  videoClient,
  type VideoAsset,
  type VideoConfig,
  type VideoColor,
  type VideoEdit,
  colorFilter,
  type VideoStrength,
  neutralColor,
} from "@/api/videoClient";
import { imagesClient, type ImageGeneration } from "@/api/imagesClient";
import { audioClient, type AudioClip } from "@/api/audioClient";
import { converterClient, type ConvertOptions } from "@/api/converterClient";
import { installModuleModels } from "@/api/client";
import { videoQueue, videoPending } from "@/lib/videoQueue";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { trimError } from "@/lib/trimRange";
import { confirmDialog } from "@/lib/appDialogs";
import { jobText } from "@/lib/jobText";
import { VideoPlayer } from "@/components/ui/VideoPlayer";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/primitives";
import { TrimControls } from "./TrimControls";
import { VideoCropEditor } from "./VideoCropEditor";
import { useT } from "@/store/settingsStore";
const field =
  "w-full min-w-0 rounded-lg border border-border/70 bg-background/70 px-3 py-2 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring";
const panel = "space-y-3 rounded-2xl border border-border/70 bg-card p-4";
const initial: VideoEdit = {
  start: 0,
  end: null,
  crop: null,
  speed: 1,
  audio: "keep",
  audio_clip_id: null,
  audio_upload_id: null,
  quality: "high",
  scale: "original",
};
const colorRanges = [
  ["brightness", 50, 150],
  ["contrast", 50, 150],
  ["saturation", 0, 200],
] as const;
function ColorControls({
  value,
  onChange,
}: {
  value: VideoColor;
  onChange: (value: VideoColor) => void;
}) {
  const t = useT();
  return (
    <section className={panel}>
      <div className="flex min-h-6 items-center justify-between">
        <span className="text-xs font-medium">{t("studio.video.color")}</span>
        {colorFilter(value) && (
          <Button
            size="xs"
            variant="outline"
            onClick={() => onChange(neutralColor)}
          >
            {t("studio.video.colorReset")}
          </Button>
        )}
      </div>
      {colorRanges.map(([name, min, max]) => (
        <label key={name} className="block text-xs">
          <span className="flex justify-between">
            {t(`studio.video.${name}`)}
            <span className="tabular-nums text-muted-foreground">
              {Math.round(value[name] * 100)}%
            </span>
          </span>
          <input
            type="range"
            className="mt-1 w-full accent-primary"
            min={min}
            max={max}
            step={5}
            value={Math.round(value[name] * 100)}
            onChange={(event) =>
              onChange({ ...value, [name]: Number(event.target.value) / 100 })
            }
          />
        </label>
      ))}
    </section>
  );
}
const strengths: VideoStrength[] = ["off", "light", "strong"];
/** A browser cannot imitate these filters, so the server draws one frame. */
function CleanUpControls({
  asset,
  position,
  denoise,
  sharpen,
  onChange,
}: {
  asset: string;
  position: number;
  denoise: VideoStrength;
  sharpen: VideoStrength;
  onChange: (value: {
    denoise?: VideoStrength;
    sharpen?: VideoStrength;
  }) => void;
}) {
  const t = useT();
  const [time, setTime] = useState(position);
  const frame = (noise: VideoStrength, sharpness: VideoStrength) =>
    `/api/studio/video/assets/${asset}/clean-up?time=${time}&denoise=${noise}&sharpen=${sharpness}`;
  const controls = [
    ["denoise", denoise],
    ["sharpen", sharpen],
  ] as const;
  return (
    <section className={panel}>
      <h3 className="text-[13.5px] font-medium">{t("studio.video.cleanUp")}</h3>
      <div className="grid grid-cols-2 gap-2">
        {controls.map(([name, value]) => (
          <label key={name} className="block text-xs">
            {t(`studio.video.${name}`)}
            <select
              className={`${field} mt-1`}
              value={value}
              onChange={(event) => {
                setTime(position);
                onChange({ [name]: event.target.value as VideoStrength });
              }}
            >
              {strengths.map((strength) => (
                <option key={strength} value={strength}>
                  {t(`studio.video.strength.${strength}`)}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      {(denoise !== "off" || sharpen !== "off") && (
        <>
          <div className="grid grid-cols-2 gap-2">
            {(
              [
                ["before", frame("off", "off")],
                ["after", frame(denoise, sharpen)],
              ] as const
            ).map(([name, src]) => (
              <figure key={name} className="min-w-0 space-y-1">
                <img
                  src={src}
                  alt={t(`studio.video.${name}`)}
                  className="h-36 w-full rounded-lg bg-muted object-none"
                />
                <figcaption className="text-center text-[11px] text-muted-foreground">
                  {t(`studio.video.${name}`)}
                </figcaption>
              </figure>
            ))}
          </div>
          <Button
            size="xs"
            variant="outline"
            disabled={time === position}
            onClick={() => setTime(position)}
          >
            {t("studio.video.useCurrentFrame")}
          </Button>
        </>
      )}
    </section>
  );
}
const trimInitial: ConvertOptions = {
  format: "mp4",
  quality: "high",
  max_edge: 0,
  bitrate: 192,
  fps: 12,
  gif_seconds: 10,
};
function stored() {
  try {
    const v = JSON.parse(localStorage.getItem("studio-video-draft") || "{}");
    return {
      model: typeof v.model === "string" ? v.model : "",
      prompt: typeof v.prompt === "string" ? v.prompt.slice(0, 2000) : "",
      seconds: validVideoDuration(v.seconds) ? Number(v.seconds) : 2,
      seed: typeof v.seed === "string" && v.seed ? v.seed : "42",
      random:
        typeof v.random === "boolean"
          ? v.random
          : !(typeof v.seed === "string" && v.seed),
    };
  } catch {
    return {
      model: "",
      prompt: "",
      seconds: 2,
      seed: "42",
      random: true,
    };
  }
}
export function VideoStudio({ active }: { active: boolean }) {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const [workspace, setWorkspace] = useState<"generate" | "extend" | "edit">(
    "generate",
  );
  const [mobile, setMobile] = useState<"controls" | "preview">("controls");
  const [config, setConfig] = useState<VideoConfig | null>(null),
    [assets, setAssets] = useState<VideoAsset[]>([]),
    [more, setMore] = useState(false);
  const [selected, setSelected] = useState<VideoAsset | null>(null);
  const selectionRevision = useRef(0);
  const [images, setImages] = useState<ImageGeneration[]>([]),
    [audio, setAudio] = useState<AudioClip[]>([]);
  const [image, setImage] = useState(""),
    [imageId, setImageId] = useState("");
  const [imageBlob, setImageBlob] = useState("");
  const submitted = useRef<{
    id: string;
    selected: VideoAsset | null;
    options: VideoEdit;
    trim: boolean;
  } | null>(null);
  const [draft, setDraft] = useState(stored);
  const [options, setOptions] = useState<VideoEdit>(initial),
    [trim, setTrim] = useState(false),
    [crop, setCrop] = useState(false);
  const [captionLoading, setCaptionLoading] = useState(false);
  const [position, setPosition] = useState(0),
    [seek, setSeek] = useState<{ time: number }>();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [replacementName, setReplacementName] = useState("");
  const [installMessage, setInstallMessage] = useState("");
  const [frameFormat, setFrameFormat] = useState<"png" | "jpeg">("png");
  const jobs = useSyncExternalStore(videoQueue.subscribe, videoQueue.snapshot);
  const completed = jobs
    .filter((job) => job.state === "completed")
    .map((job) => job.id)
    .join();
  const previous = useRef(completed);
  const input = useRef<HTMLInputElement>(null);
  async function refresh() {
    try {
      const [c, h] = await Promise.all([
        videoClient.config(),
        videoClient.history(),
      ]);
      setConfig(c);
      setAssets(h.items);
      setMore(h.more);
    } catch (e) {
      setError(errorText(e));
    }
  }
  useEffect(() => {
    if (active) void refresh();
  }, [active]);
  useEffect(() => {
    if (previous.current !== completed) {
      previous.current = completed;
      void refresh();
    }
  }, [completed]);
  useEffect(() => {
    const controller = new AbortController();
    void imagesClient
      .history(0, controller.signal)
      .then((h) =>
        setImages((current) => [
          ...h.items,
          ...current.filter(
            (item) => !h.items.some((recent) => recent.id === item.id),
          ),
        ]),
      )
      .catch(() => {});
    void audioClient
      .history(0, controller.signal)
      .then((h) => setAudio(h.items))
      .catch(() => {});
    return () => controller.abort();
  }, [active]);
  useEffect(() => {
    try {
      localStorage.setItem("studio-video-draft", JSON.stringify(draft));
    } catch {
      /* Draft persistence is optional. */
    }
  }, [draft]);
  useEffect(() => {
    const id = params.get("video");
    if (!id || !active || selected?.id === id) return;
    let live = true;
    const revision = selectionRevision.current;
    void videoClient
      .detail(id)
      .then((v) => {
        if (live && revision === selectionRevision.current) choose(v);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
    // Local selections update the route; they must not reload its previous id.
  }, [params, active]);
  useEffect(() => {
    const id = params.get("animate");
    if (!id || !active) return;
    const controller = new AbortController();
    setImageId(id);
    setImage("");
    setWorkspace("generate");
    void imagesClient
      .detail(id, controller.signal)
      .then((value) =>
        setImages((current) =>
          current.some((item) => item.id === value.id)
            ? current
            : [value, ...current],
        ),
      )
      .catch((error) => {
        if (!controller.signal.aborted) setError(errorText(error));
      });
    return () => controller.abort();
  }, [params, active]);
  function choose(asset: VideoAsset, mode: "edit" | "extend" = "edit") {
    selectionRevision.current++;
    setSelected(asset);
    setOptions({
      ...initial,
      captions: attachedCaptions(asset.recipe, asset.duration),
    });
    setTrim(false);
    setCrop(false);
    setPosition(0);
    setSeek({ time: 0 });
    setWorkspace(mode);
    setMobile("preview");
    const next = new URLSearchParams(params);
    next.set("video", asset.id);
    next.delete("animate");
    setParams(next, { replace: true });
  }
  async function action(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!active || !submitted.current) return;
    const before = submitted.current;
    const job = jobs.find((j) => j.id === before.id);
    if (job?.result && job.state === "completed") {
      submitted.current = null;
      // Opening the result would discard edits started since; it is in the
      // library when the person wants it.
      if (
        before.selected?.id === selected?.id &&
        before.options === options &&
        before.trim === trim
      )
        choose(job.result);
    }
  }, [jobs, active]);
  const source = selected ? { ...selected, kind: "video" as const } : null;
  const trimOptions = {
    ...trimInitial,
    trim_start: options.start,
    trim_end: options.end,
  };
  const rangeError = source ? trimError(source, trimOptions, trim) : null;
  const modelChoices = config?.models.filter(
    (model) =>
      (workspace !== "extend" && draft.seconds <= 2) || model.continuation,
  );
  const chosenModel =
    modelChoices?.find((model) => model.id === draft.model) ||
    modelChoices?.find((model) => model.default) ||
    modelChoices?.[0];
  const extensionSources = assets.filter((asset) => canExtendVideo(asset));
  if (
    selected &&
    canExtendVideo(selected) &&
    !extensionSources.some((asset) => asset.id === selected.id)
  )
    extensionSources.unshift(selected);
  function beginExtension(asset: VideoAsset) {
    choose(asset, "extend");
    setMobile("controls");
    setPosition(Math.max(0, asset.duration - 0.001));
    setSeek({ time: Math.max(0, asset.duration - 0.001) });
    setDraft((current) => ({
      ...current,
      model: "ltx:Lightricks/LTX-Video-2B-0.9.8",
      prompt:
        typeof asset.recipe.prompt === "string"
          ? asset.recipe.prompt.slice(0, 2000)
          : current.prompt,
    }));
  }
  const durationMaximum =
    workspace === "extend"
      ? selected
        ? extensionMaximum(selected.duration)
        : 30
      : config?.models.some((model) => model.continuation)
        ? 30
        : 2;
  const durationValid = validVideoDuration(draft.seconds, durationMaximum);
  const ready =
    !!config?.enabled && !!chosenModel?.eligible && chosenModel.installed;
  useEffect(
    () => () => {
      if (imageBlob) URL.revokeObjectURL(imageBlob);
    },
    [imageBlob],
  );
  const imagePreview =
    (image ? mediaPreviewUrl(imageBlob, window.location.origin) : undefined) ||
    images.find((i) => i.id === imageId)?.image_url;
  const pending = jobs.filter(videoPending);
  const seedValid =
    draft.random ||
    (/^\d+$/.test(draft.seed) && Number(draft.seed) <= 2 ** 32 - 1);
  async function readImage(file: File) {
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type))
      throw new Error(t("studio.video.imageError"));
    if (file.size > 20 * 1024 ** 2)
      throw new Error(t("studio.video.imageLimit"));
    const data = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(new Error(t("studio.video.imageError")));
      reader.readAsDataURL(file);
    });
    setImage(data);
    setImageBlob(URL.createObjectURL(file));
    setImageId("");
  }
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-360 space-y-3 px-4 py-4 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="sr-only">{t("studio.video.title")}</h2>
            <SegmentedControl
              ariaLabel={t("studio.video.title")}
              value={workspace}
              onChange={(mode) => {
                if (mode === "extend" && selected && canExtendVideo(selected))
                  beginExtension(selected);
                else {
                  setWorkspace(mode);
                  if (mode === "extend") setMobile("controls");
                }
              }}
              options={(["generate", "extend", "edit"] as const).map(
                (value) => ({ value, label: t(`studio.video.${value}`) }),
              )}
            />
          </div>
          <Button
            size="xs"
            variant="ghost"
            disabled={busy}
            onClick={() => void refresh()}
          >
            <RefreshCw />
            {t("studio.refresh")}
          </Button>
        </div>
        {error && (
          <p
            role="alert"
            className="rounded-xl border border-danger/30 p-3 text-xs text-danger"
          >
            {error}
          </p>
        )}
        <div className="flex gap-1 lg:hidden">
          {(["controls", "preview"] as const).map((tab) => (
            <Button
              key={tab}
              variant={mobile === tab ? "secondary" : "ghost"}
              size="sm"
              onClick={() => setMobile(tab)}
            >
              {t(`studio.video.${tab}`)}
            </Button>
          ))}
        </div>
        <div className="grid gap-4 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_220px]">
          <div
            className={`${mobile === "preview" ? "hidden" : ""} space-y-3 lg:block`}
          >
            {workspace !== "edit" ? (
              <>
                {workspace === "extend" ? (
                  <section className={panel}>
                    <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-border p-3 text-xs hover:bg-secondary/50">
                      <Upload className="size-4" />
                      {t("studio.video.upload")}
                      <input
                        type="file"
                        accept="video/*"
                        className="sr-only"
                        disabled={busy || !config?.editing_ready}
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          if (file)
                            void action(async () => {
                              if (file.size > 100 * 1024 ** 2)
                                throw new Error(t("studio.video.uploadLimit"));
                              const asset = await videoClient.upload(file);
                              choose(asset, "extend");
                              if (canExtendVideo(asset)) beginExtension(asset);
                              await refresh();
                            });
                          event.target.value = "";
                        }}
                      />
                    </label>
                    {selected && !canExtendVideo(selected) && (
                      <p
                        role="status"
                        className="text-xs text-muted-foreground"
                      >
                        {t("studio.video.extendTrimFirst")}
                      </p>
                    )}
                    <label className="block space-y-2 text-xs font-medium">
                      <span>{t("studio.video.extendSource")}</span>
                      <select
                        className={field}
                        value={selected?.id || ""}
                        aria-label={t("studio.video.extendSource")}
                        onChange={(event) => {
                          const asset = extensionSources.find(
                            (item) => item.id === event.target.value,
                          );
                          if (asset) beginExtension(asset);
                        }}
                      >
                        <option value="">
                          {t("studio.video.chooseVideo")}
                        </option>
                        {extensionSources.map((asset) => (
                          <option key={asset.id} value={asset.id}>
                            {asset.name.slice(0, 60)} ·{" "}
                            {asset.duration.toFixed(2)}s
                          </option>
                        ))}
                      </select>
                    </label>
                    <p className="text-[11px] text-muted-foreground">
                      {t("studio.video.extendHelp")}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {t("studio.video.extendSourceHelp")}
                    </p>
                    {!modelChoices?.length && (
                      <p
                        role="status"
                        className="text-[11px] text-muted-foreground"
                      >
                        {t("studio.video.extendUnavailable")}
                      </p>
                    )}
                  </section>
                ) : (
                  <section className={panel}>
                    <div className="flex items-center justify-between">
                      <h3 className="text-[13.5px] font-medium">
                        {t("studio.video.startingImage")}
                      </h3>
                      <span className="text-[11px] text-muted-foreground">
                        1152 × 720 · 24 fps
                      </span>
                    </div>
                    {imagePreview && (
                      <img
                        src={imagePreview}
                        alt={t("studio.video.startingImage")}
                        className="aspect-[8/5] w-full rounded-lg object-cover"
                      />
                    )}
                    <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-border p-4 text-xs hover:bg-secondary/50">
                      <Upload className="size-4" />
                      {t("studio.video.chooseImage")}
                      <input
                        type="file"
                        className="sr-only"
                        accept="image/png,image/jpeg,image/webp"
                        disabled={busy}
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) void action(() => readImage(f));
                          e.target.value = "";
                        }}
                      />
                    </label>
                    <select
                      aria-label={t("studio.video.libraryImage")}
                      className={field}
                      value={imageId}
                      onChange={(e) => {
                        setImageId(e.target.value);
                        setImage("");
                      }}
                    >
                      <option value="">{t("studio.video.libraryImage")}</option>
                      {images.map((i) => (
                        <option key={i.id} value={i.id}>
                          {i.prompt.slice(0, 65)}
                        </option>
                      ))}
                    </select>
                    <p className="text-[11px] text-muted-foreground">
                      {t("studio.video.centerCrop")}
                    </p>
                  </section>
                )}
                <section className={panel}>
                  <label
                    className="block text-xs font-medium"
                    htmlFor="video-prompt"
                  >
                    {t("studio.video.motion")}
                  </label>
                  <textarea
                    dir={textDirection(draft.prompt)}
                    id="video-prompt"
                    className={`${field} min-h-28 resize-y`}
                    maxLength={2000}
                    placeholder={t("studio.video.promptPlaceholder")}
                    value={draft.prompt}
                    onChange={(e) =>
                      setDraft({ ...draft, prompt: e.target.value })
                    }
                  />
                  <VideoDuration
                    value={draft.seconds}
                    maximum={durationMaximum}
                    extending={workspace === "extend"}
                    disabled={busy}
                    onChange={(seconds) => setDraft({ ...draft, seconds })}
                  />
                  {draft.seconds > 2 && (
                    <p className="text-[11px] text-muted-foreground">
                      {t("studio.video.longDurationHelp")}
                    </p>
                  )}
                  <details className="group/advanced overflow-hidden rounded-xl border border-border/60 bg-background/40">
                    <summary className="flex cursor-pointer list-none items-center gap-2 px-2.5 py-2 text-[11.5px] text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                      <SlidersHorizontal className="size-3.5" />
                      <span className="flex-1">{t("images.advanced")}</span>
                      <span className="text-[11px] tabular-nums">
                        {chosenModel?.steps ?? 8} ·{" "}
                        {draft.random ? t("images.randomSeed") : draft.seed}
                      </span>
                      <ChevronDown className="size-3.5 transition-transform group-open/advanced:rotate-180" />
                    </summary>
                    <fieldset
                      disabled={busy}
                      className="space-y-2 border-t border-border/60 px-2.5 py-2.5"
                    >
                      <label className="flex items-center gap-2 text-[11px] text-foreground">
                        <input
                          className="accent-primary"
                          type="checkbox"
                          checked={draft.random}
                          onChange={(event) =>
                            setDraft({ ...draft, random: event.target.checked })
                          }
                        />
                        {t("images.randomSeed")}
                      </label>
                      <div className="flex gap-1.5">
                        <input
                          className={`${field} h-9 py-0 font-mono text-xs tabular-nums disabled:opacity-50`}
                          type="text"
                          inputMode="numeric"
                          aria-label={t("images.seed")}
                          disabled={draft.random}
                          value={draft.seed}
                          onChange={(event) =>
                            setDraft({ ...draft, seed: event.target.value })
                          }
                        />
                        <Button
                          type="button"
                          variant="outline"
                          size="icon"
                          aria-label={t("images.randomSeed")}
                          onClick={() =>
                            setDraft({
                              ...draft,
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
                      {!seedValid && (
                        <p role="alert" className="text-xs text-danger">
                          {t("studio.video.invalidSeed")}
                        </p>
                      )}
                    </fieldset>
                  </details>
                </section>
                <section className={`${panel} text-xs`}>
                  {modelChoices && modelChoices.length > 0 && (
                    <>
                      <label className="block space-y-1 text-xs">
                        <span>{t("studio.video.model")}</span>
                        <select
                          className={field}
                          aria-label={t("studio.video.model")}
                          value={chosenModel?.id || ""}
                          disabled={busy}
                          onChange={(event) =>
                            setDraft({ ...draft, model: event.target.value })
                          }
                        >
                          {modelChoices.map((model) => (
                            <option
                              key={model.id}
                              value={model.id}
                              disabled={!model.eligible}
                            >
                              {model.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <p className="text-[11px] text-muted-foreground">
                        {t(
                          chosenModel?.evidence === "local"
                            ? "studio.video.localEvidence"
                            : "studio.video.publicEvidence",
                        )}
                      </p>
                    </>
                  )}
                  <p role="status" className="text-muted-foreground">
                    {config === null
                      ? t("studio.loading")
                      : ready
                        ? t("studio.video.modelReady")
                            .replace("{model}", chosenModel?.label || "")
                            .replace("{steps}", String(chosenModel?.steps ?? 8))
                        : !chosenModel?.eligible
                          ? chosenModel?.reason || t("studio.video.hardware")
                          : t("studio.video.setup")}
                  </p>
                  {config?.enabled &&
                    chosenModel?.eligible &&
                    !chosenModel.installed && (
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={busy}
                        onClick={() =>
                          void action(async () => {
                            setInstallMessage("");
                            let failure = "";
                            const success = await installModuleModels(
                              "video_generation",
                              (event) => {
                                if (event.event === "pull_error")
                                  failure = String(event.error);
                                if (event.status)
                                  setInstallMessage(
                                    jobText(String(event.status)),
                                  );
                              },
                              undefined,
                              chosenModel.id,
                            );
                            if (!success || failure)
                              throw new Error(
                                failure || t("studio.video.installFailed"),
                              );
                            setInstallMessage("");
                            await refresh();
                          })
                        }
                      >
                        {busy ? (
                          <Loader2 className="size-3 animate-spin" />
                        ) : null}
                        {t("studio.video.installSelected")}
                      </Button>
                    )}
                  {installMessage && busy && (
                    <p
                      role="status"
                      className="break-words text-[11px] text-muted-foreground"
                    >
                      {installMessage}
                    </p>
                  )}
                  <Button
                    size="xs"
                    variant="ghost"
                    onClick={() =>
                      window.dispatchEvent(
                        new CustomEvent("realopen-open-settings", {
                          detail: "modules",
                        }),
                      )
                    }
                  >
                    {t("studio.video.models")}
                  </Button>
                </section>
                <div className="sticky bottom-0 z-10 bg-background pb-3 pt-2">
                  {" "}
                  <Button
                    className="h-10 w-full disabled:bg-secondary disabled:text-muted-foreground disabled:opacity-100"
                    disabled={
                      busy ||
                      !ready ||
                      (workspace === "extend"
                        ? !selected || !canExtendVideo(selected, draft.seconds)
                        : !image && !imageId) ||
                      !draft.prompt.trim() ||
                      !seedValid ||
                      !durationValid ||
                      pending.length >= 8
                    }
                    onClick={() =>
                      void action(async () => {
                        const job =
                          workspace === "extend" && selected
                            ? await videoClient.extend({
                                source_id: selected.id,
                                model: chosenModel?.id,
                                prompt: draft.prompt,
                                seconds: draft.seconds,
                                seed: draft.random ? null : Number(draft.seed),
                              })
                            : await videoClient.generate({
                                model: chosenModel?.id,
                                prompt: draft.prompt,
                                ...(image
                                  ? { image: image.split(",")[1] }
                                  : { image_id: imageId }),
                                seconds: draft.seconds,
                                seed: draft.random ? null : Number(draft.seed),
                              });
                        submitted.current = {
                          id: job.id,
                          selected,
                          options,
                          trim,
                        };
                        await videoQueue.refresh();
                        setMobile("preview");
                      })
                    }
                  >
                    {busy ? (
                      <Loader2 className="animate-spin" />
                    ) : pending.length > 0 ? (
                      <ListPlus />
                    ) : (
                      <WandSparkles />
                    )}
                    {t(
                      pending.length > 0
                        ? "studio.video.addToQueue"
                        : workspace === "extend"
                          ? "studio.video.extend"
                          : "studio.video.generate",
                    )}
                  </Button>
                </div>
              </>
            ) : (
              <>
                <section className={panel}>
                  <input
                    ref={input}
                    type="file"
                    accept="video/*"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f)
                        void action(async () => {
                          if (f.size > 100 * 1024 ** 2)
                            throw new Error(t("studio.video.uploadLimit"));
                          const v = await videoClient.upload(f);
                          choose(v);
                          await refresh();
                        });
                      e.target.value = "";
                    }}
                  />
                  <Button
                    variant="outline"
                    className="w-full"
                    disabled={busy || !config?.editing_ready}
                    onClick={() => input.current?.click()}
                  >
                    <Upload />
                    {t("studio.video.upload")}
                  </Button>
                  {!config?.editing_ready && (
                    <p className="text-xs text-muted-foreground">
                      {t("studio.video.ffmpeg")}
                    </p>
                  )}
                </section>
                {selected && source && (
                  <>
                    <TrimControls
                      source={source}
                      src={selected.media_url}
                      active={active}
                      options={trimOptions}
                      enabled={trim}
                      onEnabledChange={setTrim}
                      onChange={(v) =>
                        setOptions({
                          ...options,
                          start: v.trim_start ?? 0,
                          end: v.trim_end ?? null,
                        })
                      }
                      onPreviewSeek={(time) => {
                        setSeek({ time });
                        setPosition(time);
                      }}
                    />
                    <section className={panel}>
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium">
                          {t("studio.video.crop")}
                        </span>
                        <Button
                          size="xs"
                          variant={crop ? "secondary" : "outline"}
                          aria-pressed={crop}
                          onClick={() => setCrop(!crop)}
                        >
                          {t(
                            crop
                              ? "studio.video.doneCrop"
                              : "studio.video.adjustCrop",
                          )}
                        </Button>
                      </div>
                      <p className="text-[11px] text-muted-foreground">
                        {options.crop
                          ? `${Math.round(options.crop.width * 100)}% × ${Math.round(options.crop.height * 100)}%`
                          : t("studio.video.fullFrame")}
                      </p>
                      <label className="block text-xs">
                        {t("studio.video.exportSpeed")}
                        <select
                          className={`${field} mt-1`}
                          value={options.speed}
                          onChange={(e) =>
                            setOptions({
                              ...options,
                              speed: Number(e.target.value),
                            })
                          }
                        >
                          {[0.5, 1, 1.5, 2].map((n) => (
                            <option key={n} value={n}>
                              {n}×
                            </option>
                          ))}
                        </select>
                      </label>
                      <p className="text-[11px] text-muted-foreground">
                        {t("studio.video.speedHint")}
                      </p>
                    </section>
                    <ColorControls
                      value={options.color ?? neutralColor}
                      onChange={(color) =>
                        setOptions((current) => ({ ...current, color }))
                      }
                    />
                    {selected && (
                      <CleanUpControls
                        key={selected.id}
                        asset={selected.id}
                        position={position}
                        denoise={options.denoise ?? "off"}
                        sharpen={options.sharpen ?? "off"}
                        onChange={(value) =>
                          setOptions((current) => ({ ...current, ...value }))
                        }
                      />
                    )}
                    <section className={panel}>
                      <label className="block text-xs">
                        {t("studio.video.audio")}
                        <select
                          className={`${field} mt-1`}
                          value={options.audio}
                          onChange={(e) =>
                            setOptions({
                              ...options,
                              audio: e.target.value as VideoEdit["audio"],
                              audio_clip_id: null,
                              audio_upload_id: null,
                            })
                          }
                        >
                          {["keep", "mute", "replace"].map((v) => (
                            <option key={v} value={v}>
                              {t(`studio.video.audio.${v}`)}
                            </option>
                          ))}
                        </select>
                      </label>
                      {options.audio === "replace" && (
                        <>
                          <select
                            aria-label={t("studio.video.speech")}
                            className={field}
                            value={options.audio_clip_id || ""}
                            onChange={(e) => {
                              setOptions({
                                ...options,
                                audio_clip_id: e.target.value || null,
                                audio_upload_id: null,
                              });
                              setReplacementName("");
                            }}
                          >
                            <option value="">{t("studio.video.speech")}</option>
                            {audio.map((a) => (
                              <option key={a.id} value={a.id}>
                                {a.text.slice(0, 65)}
                              </option>
                            ))}
                          </select>
                          <label className="block cursor-pointer rounded-lg border border-border p-2 text-xs">
                            {replacementName || t("studio.video.uploadAudio")}
                            <input
                              className="sr-only"
                              type="file"
                              accept="audio/*"
                              disabled={busy}
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f)
                                  void action(async () => {
                                    const v = await converterClient.upload(
                                      f,
                                      new AbortController().signal,
                                    );
                                    if (!v.audio)
                                      throw new Error(
                                        t("studio.video.noAudio"),
                                      );
                                    setOptions({
                                      ...options,
                                      audio_clip_id: null,
                                      audio_upload_id: v.id,
                                    });
                                    setReplacementName(v.name);
                                  });
                                e.target.value = "";
                              }}
                            />
                          </label>
                          <p className="text-[11px] text-muted-foreground">
                            {t("studio.video.audioLength")}
                          </p>
                        </>
                      )}
                    </section>
                    <VideoCaptionControls
                      key={selected.id}
                      value={options.captions ?? null}
                      duration={selected.duration}
                      capabilities={config?.captions}
                      disabled={busy}
                      onChange={(captions) =>
                        setOptions((current) => ({ ...current, captions }))
                      }
                      onBusyChange={setCaptionLoading}
                    />
                    {captionRangeError(
                      options.captions,
                      selected.duration,
                      trim ? options.start : 0,
                      trim ? options.end : null,
                    ) && (
                      <p role="alert" className="text-xs text-danger">
                        {t("videoCaptions.rangeError")}
                      </p>
                    )}
                    <section className={panel}>
                      <div className="flex gap-2">
                        <label className="min-w-0 flex-1 text-xs">
                          {t("studio.video.quality")}
                          <select
                            className={`${field} mt-1`}
                            value={options.quality}
                            onChange={(e) =>
                              setOptions({
                                ...options,
                                quality: e.target.value as VideoEdit["quality"],
                              })
                            }
                          >
                            {["high", "balanced"].map((v) => (
                              <option key={v} value={v}>
                                {t(`studio.video.${v}`)}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                      <p className="text-[11px] text-muted-foreground">
                        {t("studio.video.nonDestructive")}
                      </p>
                      <Button
                        className="w-full"
                        disabled={
                          busy ||
                          !!rangeError ||
                          captionLoading ||
                          (!!options.captions &&
                            !config?.captions?.[options.captions.mode]) ||
                          captionRangeError(
                            options.captions,
                            selected.duration,
                            trim ? options.start : 0,
                            trim ? options.end : null,
                          ) ||
                          !config?.editing_ready ||
                          (options.audio === "replace" &&
                            !options.audio_clip_id &&
                            !options.audio_upload_id) ||
                          pending.length >= 8
                        }
                        onClick={() =>
                          void action(async () => {
                            const job = await videoClient.edit(selected.id, {
                              ...options,
                              start: trim ? options.start : 0,
                              end: trim ? options.end : null,
                            });
                            submitted.current = {
                              id: job.id,
                              selected,
                              options,
                              trim,
                            };
                            await videoQueue.refresh();
                            setMobile("preview");
                          })
                        }
                      >
                        <Download />
                        {t("studio.video.export")}
                      </Button>
                    </section>
                  </>
                )}
              </>
            )}
          </div>
          <div
            className={`${mobile === "controls" ? "hidden" : ""} min-w-0 space-y-3 lg:block`}
          >
            <section className={`${panel} min-h-72`}>
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-medium">
                  {t("studio.video.preview")}
                </h3>
                {selected && (
                  <span className="text-[11px] tabular-nums text-muted-foreground">
                    {selected.width} × {selected.height} ·{" "}
                    {selected.duration.toFixed(2)}s
                  </span>
                )}
              </div>
              {selected ? (
                <>
                  {crop ? (
                    <VideoCropEditor
                      asset={selected}
                      value={options.crop}
                      filter={colorFilter(options.color)}
                      onChange={(value) =>
                        setOptions({ ...options, crop: value })
                      }
                    />
                  ) : (
                    <VideoPlayer
                      key={selected.id}
                      src={selected.media_url}
                      label={selected.name}
                      shortcutsEnabled={active}
                      previewStart={trim ? options.start : 0}
                      previewEnd={trim ? options.end : null}
                      previewPosition={seek}
                      onTimeChange={setPosition}
                      filter={
                        workspace === "edit"
                          ? colorFilter(options.color)
                          : undefined
                      }
                      overlay={(container) => (
                        <VideoCaptionPreview
                          key={selected.id}
                          container={container}
                          value={
                            workspace === "edit"
                              ? (options.captions ?? null)
                              : attachedCaptions(
                                  selected.recipe,
                                  selected.duration,
                                )
                          }
                          time={position}
                          width={selected.width}
                          height={selected.height}
                        />
                      )}
                    />
                  )}
                  <p
                    className="truncate text-xs text-muted-foreground"
                    title={selected.name}
                  >
                    {selected.name}
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    {canExtendVideo(selected) && (
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={busy}
                        onClick={() => beginExtension(selected)}
                      >
                        <WandSparkles />
                        {t("studio.video.extend")}
                      </Button>
                    )}
                    <Button asChild size="xs" variant="outline">
                      <a href={`${selected.media_url}?download=true`} download>
                        <Download />
                        {t("studio.video.download")}
                      </a>
                    </Button>
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-label={t("studio.video.delete")}
                      title={t("studio.video.delete")}
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          if (
                            !(await confirmDialog(
                              t("studio.video.deleteConfirm"),
                              {
                                danger: true,
                                confirmLabel: t("studio.video.delete"),
                              },
                            ))
                          )
                            return;
                          await videoClient.delete(selected.id);
                          setSelected(null);
                          const next = new URLSearchParams(params);
                          next.delete("video");
                          setParams(next, { replace: true });
                          await refresh();
                        })
                      }
                    >
                      <Trash2 />
                    </Button>
                  </div>
                  <div
                    role="group"
                    aria-label={t("studio.video.frameSnapshot")}
                    className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3"
                  >
                    <span className="text-xs font-medium text-muted-foreground">
                      {t("studio.video.frameSnapshot")}
                    </span>
                    <select
                      aria-label={t("studio.video.frameFormat")}
                      className="rounded border border-border bg-background px-2 py-1 text-xs"
                      value={frameFormat}
                      onChange={(e) =>
                        setFrameFormat(
                          e.target.value === "jpeg" ? "jpeg" : "png",
                        )
                      }
                    >
                      <option value="png">PNG</option>
                      <option value="jpeg">JPEG</option>
                    </select>
                    <Button asChild size="xs" variant="ghost">
                      <a
                        href={`/api/studio/video/assets/${selected.id}/frame?time=${Math.max(0, Math.min(position, selected.duration - 0.001))}&format=${frameFormat}`}
                        download
                      >
                        {t("studio.video.extract")} · {position.toFixed(2)}s
                      </a>
                    </Button>
                  </div>
                  {selected.origin === "generated" && (
                    <p className="text-[11px] text-muted-foreground">
                      {t("studio.video.generatedModelInfo")
                        .replace(
                          "{model}",
                          config?.models.find(
                            (model) => model.id === selected.recipe.model,
                          )?.label ||
                            String(selected.recipe.model || "LTX-Video 2B"),
                        )
                        .replace(
                          "{steps}",
                          String(selected.recipe.steps || 8),
                        )}{" "}
                      · {t("studio.video.seed")}:{" "}
                      {String(selected.recipe.seed ?? "")}
                    </p>
                  )}
                </>
              ) : (
                <div className="flex min-h-60 flex-col items-center justify-center gap-3 text-center">
                  <Film className="size-9 text-muted-foreground" />
                  <h3 className="text-sm font-medium">
                    {t("studio.video.emptyTitle")}
                  </h3>
                  <p className="max-w-sm text-xs text-muted-foreground">
                    {t("studio.video.emptyHint")}
                  </p>
                  {workspace === "generate" && imagePreview && (
                    <img
                      src={imagePreview}
                      alt={t("studio.video.startingImage")}
                      className="max-h-44 rounded-lg"
                    />
                  )}
                </div>
              )}
            </section>
            {pending.length > 0 && (
              <section className={panel}>
                <h3 className="text-[13.5px] font-medium">
                  {t("studio.video.processing")}
                </h3>
                {pending.map((job) => (
                  <div
                    key={job.id}
                    className="flex items-center justify-between gap-2 text-xs"
                  >
                    <p
                      role="status"
                      className="flex items-center gap-2 text-muted-foreground"
                    >
                      <Loader2 className="size-3 animate-spin" />
                      {jobText(job.message)}
                    </p>
                    <Button
                      size="xs"
                      variant="ghost"
                      onClick={() =>
                        void action(async () => {
                          await videoClient.cancel(job.id);
                          await videoQueue.refresh();
                        })
                      }
                    >
                      {t("common.cancel")}
                    </Button>
                  </div>
                ))}
              </section>
            )}
            {jobs
              .filter((j) => j.state === "failed")
              .slice(0, 2)
              .map((j) => (
                <p
                  key={j.id}
                  role="alert"
                  className="rounded-xl border border-danger/30 p-3 text-xs text-danger"
                >
                  {jobText(j.message)}
                </p>
              ))}
          </div>
          <aside className={`${panel} self-start lg:col-span-2 xl:col-span-1`}>
            <h3 className="text-[13.5px] font-medium">
              {t("studio.video.history")}
            </h3>
            {!assets.length && (
              <p className="text-xs text-muted-foreground">
                {t("studio.video.historyEmpty")}
              </p>
            )}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-1">
              {assets.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  aria-pressed={selected?.id === v.id}
                  onClick={() => choose(v)}
                  className={`min-w-0 overflow-hidden rounded-lg border text-start transition-colors focus-visible:ring-2 focus-visible:ring-ring ${selected?.id === v.id ? "border-primary/70" : "border-border/70 hover:border-primary/40"}`}
                >
                  <img
                    src={v.thumbnail_url}
                    alt=""
                    loading="lazy"
                    className="aspect-video w-full object-cover"
                  />
                  <div className="space-y-1 p-2">
                    <p className="line-clamp-2 text-xs">{v.name}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {v.duration.toFixed(1)}s · {v.width} × {v.height}
                    </p>
                  </div>
                </button>
              ))}
            </div>
            {more && (
              <Button
                size="xs"
                variant="ghost"
                onClick={() =>
                  void action(async () => {
                    const h = await videoClient.history(assets.length);
                    setAssets([...assets, ...h.items]);
                    setMore(h.more);
                  })
                }
              >
                {t("lens.loadMore")}
              </Button>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}

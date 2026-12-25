import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { SubtitleEditor } from "./SubtitleEditor";
import { useSearchParams } from "react-router-dom";
import { transcriptionQueue } from "@/lib/transcriptionQueue";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { FileText, Loader2, Upload, Trash2, Download } from "lucide-react";
import {
  transcriptionClient as client,
  transcriptionPending,
  type Transcript,
  type TranscriptionConfig,
} from "@/api/transcriptionClient";
import { audioClient, type AudioClip } from "@/api/audioClient";
import { videoClient, type VideoAsset } from "@/api/videoClient";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import { VideoPlayer } from "@/components/ui/VideoPlayer";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/lib/appDialogs";
import { transcriptDraft, unsavedTranscripts } from "@/lib/unsavedWork";
import { jobText } from "@/lib/jobText";
import { SpeechLanguageSelect } from "@/components/ui/SpeechLanguageSelect";
import { speechLanguageName, type SpeechLanguage } from "@/lib/speechLanguages";
import { spokenLanguage, useSettingsStore, useT } from "@/store/settingsStore";

/** The text of a transcript, with the changes left without saving. */
const shownText = (detail: Transcript) =>
  transcriptDraft(detail.id, detail.text ?? "")?.text ?? detail.text ?? "";

export function TranscriptionStudio({ active }: { active: boolean }) {
  const t = useT();
  const [config, setConfig] = useState<TranscriptionConfig | null>(null);
  const jobs = useSyncExternalStore(
    transcriptionQueue.subscribe,
    transcriptionQueue.snapshot,
  );
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Transcript | null>(null);
  const [text, setText] = useState("");
  const [withSubtitles, setWithSubtitles] = useState(true);
  const [timingMethod, setTimingMethod] = useState<"aligned" | "estimated">(
    "aligned",
  );
  const [alignmentLanguage, setAlignmentLanguage] = useState("");
  // A recording can be in another language than the user's own speech.
  const [language, setLanguage] = useState<SpeechLanguage>(
    () => useSettingsStore.getState().speechLanguage,
  );
  const [installStatus, setInstallStatus] = useState("");
  const installation = useRef<AbortController | null>(null);
  useEffect(() => () => installation.current?.abort(), []);
  useEffect(() => {
    const supported = config?.alignment?.languages;
    if (!supported?.length || alignmentLanguage) return;
    const code = spokenLanguage();
    const name = code === "auto" ? "" : speechLanguageName(code, "en");
    if (supported.includes(name)) setAlignmentLanguage(name);
    // Aligning in another language would also transcribe in that language.
    else setTimingMethod("estimated");
  }, [config]);
  const [subtitleDirty, setSubtitleDirty] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState("");
  const [source, setSource] = useState("");
  const [audio, setAudio] = useState<AudioClip[]>([]);
  const [video, setVideo] = useState<VideoAsset[]>([]);
  const [more, setMore] = useState(false);
  const selection = useRef<string | null>(null);
  const completed = useRef<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const dirty =
    subtitleDirty ||
    (selected?.state === "completed" && text !== selected.text);
  useEffect(() => {
    // Subtitles keep their own changes.
    if (selected?.state !== "completed" || selected.subtitles) return;
    const base = selected.text ?? "";
    if (text !== base) unsavedTranscripts.set(selected.id, { base, text });
    else unsavedTranscripts.delete(selected.id);
  }, [selected, text]);
  const pending = jobs.filter(transcriptionPending);
  async function sources(reset = false) {
    const [a, v] = await Promise.all([
      audioClient.history(reset ? 0 : audio.length),
      videoClient.history(reset ? 0 : video.length),
    ]);
    setAudio((current) => (reset ? a.items : [...current, ...a.items]));
    setVideo((current) => (reset ? v.items : [...current, ...v.items]));
    setMore(a.more || v.more);
  }
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    void client
      .config(controller.signal)
      .then(setConfig)
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    void sources(true).catch((e) => {
      if (!controller.signal.aborted) setError(errorText(e));
    });
    async function poll() {
      try {
        const id = selection.current;
        if (id) {
          const detail = await client.get(id, controller.signal);
          if (!controller.signal.aborted && selection.current === id) {
            if (detail.state === "completed" && completed.current !== id) {
              completed.current = id;
              setText(shownText(detail));
            } else if (detail.state !== "completed") setText(detail.text || "");
            setSelected((current) =>
              current?.state === "completed" ? current : detail,
            );
          }
        }
      } catch (e) {
        if (!controller.signal.aborted) setError(errorText(e));
      } finally {
        if (!controller.signal.aborted)
          timer = setTimeout(() => void poll(), 1500);
      }
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [active]);
  useEffect(() => {
    if (!file) {
      setPreview("");
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  async function action(fn: () => Promise<void>) {
    setError("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function choose(job: Transcript) {
    if (job.id === selected?.id) return;
    if (dirty && !(await confirmDialog(t("transcribe.discard")))) return;
    const left = selected?.id;
    selection.current = job.id;
    const detail = await client.get(job.id);
    if (selection.current !== job.id) return;
    completed.current = detail.state === "completed" ? detail.id : null;
    if (left) unsavedTranscripts.delete(left);
    setSelected(detail);
    setText(shownText(detail));
    const next = new URLSearchParams(params);
    next.set("transcript", job.id);
    setParams(next, { replace: true });
  }
  const transcriptId = params.get("transcript");
  useEffect(() => {
    if (!active || !transcriptId || transcriptId === selection.current) return;
    const controller = new AbortController();
    selection.current = transcriptId;
    void client
      .get(transcriptId, controller.signal)
      .then((detail) => {
        if (controller.signal.aborted || selection.current !== transcriptId)
          return;
        completed.current = detail.state === "completed" ? detail.id : null;
        setSelected(detail);
        setText(shownText(detail));
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [active, transcriptId]);
  const chosenAudio = source.startsWith("audio:")
    ? audio.find((x) => x.id === source.slice(6))
    : null;
  const chosenVideo = source.startsWith("video:")
    ? video.find((x) => x.id === source.slice(6))
    : null;
  const alignmentRequired = withSubtitles && timingMethod === "aligned";
  const subtitleOptions = alignmentRequired
    ? {
        timing_method: "aligned" as const,
        alignment_language: alignmentLanguage,
      }
    : { language: spokenLanguage(language) };
  const media = preview || chosenAudio?.audio_url || chosenVideo?.media_url;
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-360 space-y-3 px-4 py-4 sm:px-6">
        {error && (
          <p
            role="alert"
            className="rounded-xl border border-danger/30 p-3 text-xs text-danger"
          >
            {error}
          </p>
        )}
        <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_220px]">
          <div className="space-y-3">
            <section className="space-y-3 rounded-2xl border border-border/70 bg-card p-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-medium">
                  {t("transcribe.source")}
                </h3>
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      setConfig(await client.config());
                      await sources(true);
                    })
                  }
                >
                  {t("studio.refresh")}
                </Button>
              </div>
              <input
                ref={input}
                type="file"
                accept="audio/*,video/*"
                className="hidden"
                disabled={busy}
                onChange={(e) => {
                  const value = e.target.files?.[0];
                  e.target.value = "";
                  if (!value) return;
                  if (value.size > 100 * 1024 ** 2) {
                    setError(t("transcribe.uploadLimit"));
                    return;
                  }
                  setFile(value);
                  setSource("");
                }}
              />
              <Button
                variant="outline"
                className="w-full"
                disabled={busy}
                onClick={() => input.current?.click()}
              >
                <Upload />
                {t("transcribe.upload")}
              </Button>
              {file && (
                <p className="truncate text-xs" title={file.name}>
                  {file.name}
                </p>
              )}
              <label className="block space-y-1 text-xs">
                <span>{t("transcribe.savedClip")}</span>
                <select
                  className="w-full rounded-lg border border-border bg-background p-2"
                  value={source}
                  disabled={busy}
                  onChange={(e) => {
                    setSource(e.target.value);
                    setFile(null);
                  }}
                >
                  <option value="">{t("transcribe.chooseClip")}</option>
                  <optgroup label={t("studio.audio")}>
                    {audio.map((a) => (
                      <option key={a.id} value={`audio:${a.id}`}>
                        {a.text.slice(0, 65)}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label={t("studio.video")}>
                    {video
                      .filter((v) => v.audio)
                      .map((v) => (
                        <option key={v.id} value={`video:${v.id}`}>
                          {v.name}
                        </option>
                      ))}
                  </optgroup>
                </select>
              </label>
              {more && (
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={() => void action(() => sources())}
                >
                  {t("transcribe.moreClips")}
                </Button>
              )}
              <p className="text-[11px] text-muted-foreground">
                {t("transcribe.uploadLimit")}
              </p>
              {!config?.ready && (
                <div className="space-y-1 text-xs text-muted-foreground">
                  <p>{t("transcribe.unavailable")}</p>
                  <Button
                    size="xs"
                    variant="ghost"
                    onClick={() =>
                      window.dispatchEvent(
                        new CustomEvent("realopen-open-settings", {
                          detail: "voice",
                        }),
                      )
                    }
                  >
                    {t("settings.voice.openSettings")}
                  </Button>
                </div>
              )}
              <label className="flex items-start gap-2 text-xs">
                <input
                  type="checkbox"
                  checked={withSubtitles}
                  disabled={busy}
                  onChange={(event) => setWithSubtitles(event.target.checked)}
                />
                <span>
                  {t("subtitles.generate")}
                  <span className="mt-1 block text-[11px] text-muted-foreground">
                    {t("subtitles.generationHelp")}
                  </span>
                </span>
              </label>
              {!alignmentRequired && (
                <label className="block space-y-1 text-xs">
                  <span>{t("speechLanguage.label")}</span>
                  <SpeechLanguageSelect
                    value={language}
                    onValueChange={setLanguage}
                    disabled={busy}
                    className="w-full rounded-lg border border-border bg-background p-2"
                  />
                </label>
              )}
              {withSubtitles && (
                <div className="space-y-3 rounded-lg border border-border p-3 text-xs">
                  <label className="block space-y-1">
                    <span>{t("subtitles.timingMethod")}</span>
                    <select
                      value={timingMethod}
                      disabled={busy}
                      className="w-full rounded-lg border border-border bg-background p-2"
                      onChange={(event) =>
                        setTimingMethod(
                          event.target.value === "aligned"
                            ? "aligned"
                            : "estimated",
                        )
                      }
                    >
                      <option value="aligned">
                        {t("subtitles.wordAligned")}
                      </option>
                      <option value="estimated">
                        {t("subtitles.estimated")}
                      </option>
                    </select>
                  </label>
                  {alignmentRequired && (
                    <>
                      <label className="block space-y-1">
                        <span>{t("subtitles.language")}</span>
                        <select
                          value={alignmentLanguage}
                          disabled={busy}
                          className="w-full rounded-lg border border-border bg-background p-2"
                          onChange={(event) =>
                            setAlignmentLanguage(event.target.value)
                          }
                        >
                          <option value="">
                            {t("subtitles.chooseLanguage")}
                          </option>
                          {(config?.alignment?.languages ?? []).map(
                            (language) => (
                              <option key={language} value={language}>
                                {language}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                      <p className="text-[11px] text-muted-foreground">
                        {t("subtitles.languageHelp")}
                      </p>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>
                          Qwen3-ForcedAligner
                          {config?.alignment?.label
                            ? ` · ${config.alignment.label}`
                            : ""}
                        </span>
                        {config?.alignment?.eligible &&
                          !config.alignment.installed && (
                            <Button
                              size="xs"
                              variant="outline"
                              disabled={busy}
                              onClick={() =>
                                void action(async () => {
                                  const controller = new AbortController();
                                  installation.current = controller;
                                  setInstallStatus(t("subtitles.installing"));
                                  try {
                                    await client.installAlignment(
                                      setInstallStatus,
                                      controller.signal,
                                    );
                                    setConfig(await client.config());
                                  } finally {
                                    installation.current = null;
                                    setInstallStatus("");
                                  }
                                })
                              }
                            >
                              {t("subtitles.install")}
                            </Button>
                          )}
                      </div>
                      <p
                        role="status"
                        className="text-[11px] text-muted-foreground"
                      >
                        {installStatus ||
                          (!config?.alignment?.eligible
                            ? t("subtitles.unsupportedHardware")
                            : config.alignment.installed
                              ? t("subtitles.ready")
                              : t("subtitles.installHelp"))}
                      </p>
                    </>
                  )}
                </div>
              )}
              <Button
                className="w-full"
                disabled={
                  busy ||
                  !config?.ready ||
                  (alignmentRequired &&
                    (!config?.alignment?.eligible ||
                      !config.alignment.installed ||
                      !alignmentLanguage)) ||
                  (!file && !source) ||
                  pending.length >= 8
                }
                onClick={() =>
                  void action(async () => {
                    if (
                      dirty &&
                      !(await confirmDialog(t("transcribe.discard")))
                    )
                      return;
                    const job = file
                      ? await client.upload(
                          file,
                          withSubtitles,
                          subtitleOptions,
                        )
                      : await client.create(
                          chosenAudio
                            ? {
                                audio_id: chosenAudio.id,
                                subtitles: withSubtitles,
                                ...subtitleOptions,
                              }
                            : {
                                video_id: chosenVideo!.id,
                                subtitles: withSubtitles,
                                ...subtitleOptions,
                              },
                        );
                    if (selected) unsavedTranscripts.delete(selected.id);
                    selection.current = job.id;
                    completed.current = null;
                    setSelected(job);
                    setText("");
                    const next = new URLSearchParams(params);
                    next.set("transcript", job.id);
                    setParams(next, { replace: true });
                    await transcriptionQueue.refresh();
                  })
                }
              >
                {busy ? <Loader2 className="animate-spin" /> : <FileText />}
                {t(
                  pending.length
                    ? "studio.video.addToQueue"
                    : "transcribe.start",
                )}
              </Button>
            </section>
            {media &&
              !(
                selected?.subtitles &&
                selected.state === "completed" &&
                selected.preview_url
              ) && (
                <section className="rounded-2xl border border-border/70 bg-card p-3">
                  {chosenVideo || file?.type.startsWith("video/") ? (
                    <VideoPlayer
                      src={media}
                      label={file?.name || chosenVideo?.name || ""}
                      shortcutsEnabled={active}
                    />
                  ) : (
                    <AudioPlayer
                      src={media}
                      label={file?.name || chosenAudio?.text || ""}
                      shortcutsEnabled={active}
                    />
                  )}
                </section>
              )}
          </div>
          <section className="space-y-3 rounded-2xl border border-border/70 bg-card p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-medium">
                {t("transcribe.transcript")}
              </h3>
              {selected && (
                <span className="text-xs text-muted-foreground">
                  {Math.round(selected.duration)}s
                </span>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              {selected
                ? transcriptionPending(selected)
                  ? t("transcribe.processing")
                  : jobText(selected.message)
                : t("transcribe.empty")}
            </p>
            {selected && transcriptionPending(selected) && (
              <>
                <progress
                  className="h-1 w-full"
                  max={100}
                  value={selected.percent}
                  aria-label={t("transcribe.progress")}
                />
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={selected.state === "cancelling"}
                  onClick={() =>
                    void action(async () => {
                      setSelected(await client.cancel(selected.id));
                    })
                  }
                >
                  {t("common.cancel")}
                </Button>
              </>
            )}
            {selected?.state === "completed" && selected.subtitles && (
              <SubtitleEditor
                key={selected.id}
                transcript={selected}
                active={active}
                onDirty={setSubtitleDirty}
                onSaved={(value) => {
                  // Another transcript may have been opened during the save.
                  if (selection.current !== value.id) return;
                  setSelected(value);
                  setText(value.text ?? "");
                  setSubtitleDirty(false);
                }}
              />
            )}
            <textarea
              dir={textDirection(text)}
              readOnly={!!selected?.subtitles}
              aria-label={t("transcribe.transcript")}
              className="min-h-80 w-full resize-y rounded-lg border border-border bg-background p-3 text-sm leading-relaxed"
              value={text}
              maxLength={1000000}
              disabled={selected?.state !== "completed" || busy}
              onChange={(e) => setText(e.target.value)}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                disabled={!dirty || busy || !!selected?.subtitles}
                onClick={() =>
                  void action(async () => {
                    if (selected)
                      setSelected(await client.save(selected.id, text));
                  })
                }
              >
                {t("transcribe.save")}
              </Button>
              {(["txt", "json"] as const).map((format) => (
                <Button
                  key={format}
                  size="sm"
                  variant="outline"
                  disabled={selected?.state !== "completed" || dirty || busy}
                  asChild
                >
                  <a
                    href={
                      selected?.state === "completed" && !dirty
                        ? client.exportUrl(selected.id, format)
                        : undefined
                    }
                    download
                    onClick={(e) => {
                      if (dirty || busy || selected?.state !== "completed")
                        e.preventDefault();
                    }}
                  >
                    <Download />
                    {format.toUpperCase()}
                  </a>
                </Button>
              ))}
            </div>
            {dirty && (
              <p role="status" className="text-xs text-muted-foreground">
                {t("transcribe.saveBeforeExport")}
              </p>
            )}
            <p className="text-[11px] text-muted-foreground">
              {t(
                selected?.subtitles
                  ? "subtitles.transcriptHelp"
                  : "transcribe.timingNote",
              )}
            </p>
          </section>
          <section className="space-y-2 rounded-2xl border border-border/70 bg-card p-3 xl:max-h-[70vh] xl:overflow-y-auto">
            <h3 className="text-sm font-medium">{t("transcribe.history")}</h3>
            {jobs.map((job) => (
              <div
                key={job.id}
                className="flex items-center gap-1 rounded-lg border border-border p-2"
              >
                <button
                  className="min-w-0 flex-1 text-start text-xs"
                  disabled={busy}
                  onClick={() => void action(() => choose(job))}
                >
                  <p className="truncate">{job.name}</p>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    {transcriptionPending(job)
                      ? t("transcribe.processing")
                      : t(`transcribe.state.${job.state}`)}
                  </p>
                </button>
                {!transcriptionPending(job) && (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={t("transcribe.delete")}
                    onClick={() =>
                      void action(async () => {
                        if (
                          !(await confirmDialog(t("transcribe.deleteConfirm"), {
                            danger: true,
                            confirmLabel: t("transcribe.delete"),
                          }))
                        )
                          return;
                        await client.delete(job.id);
                        unsavedTranscripts.delete(job.id);
                        await transcriptionQueue.refresh();
                        if (selection.current === job.id) {
                          selection.current = null;
                          setSelected(null);
                          setText("");
                          const next = new URLSearchParams(params);
                          next.delete("transcript");
                          setParams(next, { replace: true });
                        }
                      })
                    }
                  >
                    <Trash2 />
                  </Button>
                )}
              </div>
            ))}
          </section>
        </div>
      </div>
    </div>
  );
}

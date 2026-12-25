import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { AudioEnhanceStudio } from "./AudioEnhanceStudio";
import { TranscriptionStudio } from "./TranscriptionStudio";
import { AudioExportMenu } from "./AudioExportMenu";
import { VoicePreview } from "@/components/settings/VoiceTools";
import { confirmDialog } from "@/lib/appDialogs";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Headphones, Loader2, Mic2 } from "lucide-react";
import { audioClient, type AudioClip } from "@/api/audioClient";
import { fetchVoiceSettings, fetchVoices } from "@/api/client";
import { canGenerateSpeech } from "@/lib/speechReadiness";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import {
  audioQueue,
  AUDIO_QUEUE_LIMIT,
  isAudioPending,
} from "@/lib/audioQueue";
import { AudioQueuePanel } from "./AudioQueuePanel";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/primitives";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import { formatNumber } from "@/lib/format";

function SpeechStudio({ active: pageActive = true }: { active?: boolean }) {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(() => {
    try {
      return (localStorage.getItem("studio-speech-draft") || "").slice(0, 4000);
    } catch {
      return "";
    }
  });
  const [voice, setVoice] = useState("");
  const [voices, setVoices] = useState<{ id: string; name: string }[]>([]);
  const [ready, setReady] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [clips, setClips] = useState<AudioClip[]>([]);
  const [selected, setSelected] = useState<AudioClip | null>(null);
  const [mobileView, setMobileView] = useState<"create" | "results">("create");
  const jobs = useSyncExternalStore(audioQueue.subscribe, audioQueue.snapshot);
  const seen = useRef(
    new Set(jobs.flatMap((job) => (job.result ? [job.result.id] : []))),
  );
  const active = jobs.find(isAudioPending);
  const [retry, setRetry] = useState(0);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void Promise.all([
      fetchVoiceSettings(),
      fetchVoices(),
      fetch("/api/voice/status", { signal: controller.signal }).then(
        (response) => {
          if (!response.ok) throw new Error(t("studio.audioUnavailable"));
          return response.json();
        },
      ),
      audioClient.history(0, controller.signal),
    ])
      .then(([settings, choices, status, history]) => {
        if (controller.signal.aborted) return;
        const available = new Set([
          ...choices.builtin,
          ...choices.custom.map((value) => value.voice),
        ]);
        setVoice((current) =>
          available.has(current)
            ? current
            : available.has(settings.voice)
              ? settings.voice
              : choices.builtin[0] || "",
        );
        setVoices([
          ...choices.builtin.map((id) => ({
            id,
            name: id
              .replace(/_/g, " ")
              .replace(/\b\w/g, (value) => value.toUpperCase()),
          })),
          ...choices.custom.map((value) => ({
            id: value.voice,
            name: value.name,
          })),
        ]);
        setReady(canGenerateSpeech(status));
        setClips((prev) => [
          ...prev,
          ...history.items.filter(
            (clip) => !prev.some((old) => old.id === clip.id),
          ),
        ]);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [retry]);
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        localStorage.setItem("studio-speech-draft", text);
      } catch {
        /* Optional persistence. */
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [text]);
  useEffect(() => {
    const changed = () => setRetry((value) => value + 1);
    window.addEventListener("realopen-voices-changed", changed);
    return () => window.removeEventListener("realopen-voices-changed", changed);
  }, []);
  const clipId = params.get("clip");
  useEffect(() => {
    if (!clipId) {
      setSelected(null);
      return;
    }
    const controller = new AbortController();
    setSelected(null);
    void audioClient
      .detail(clipId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          setSelected(value);
          setMobileView("results");
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      });
    return () => controller.abort();
  }, [clipId]);
  useEffect(() => {
    const results = jobs
      .flatMap((job) =>
        job.result && !seen.current.has(job.result.id) ? [job.result] : [],
      )
      .reverse();
    if (!results.length) return;
    results.forEach((clip) => seen.current.add(clip.id));
    setClips((prev) => [
      ...results,
      ...prev.filter((clip) => !results.some((value) => value.id === clip.id)),
    ]);
    setSelected(results[0]);
  }, [jobs]);
  const choose = (clip: AudioClip) => {
    setSelected(clip);
    setError("");
    setMobileView("results");
    const next = new URLSearchParams(params);
    next.set("clip", clip.id);
    setParams(next, { replace: true });
  };
  const canRun =
    ready &&
    !loading &&
    text.trim().length > 0 &&
    text.length <= 4000 &&
    voices.some((item) => item.id === voice) &&
    jobs.filter(isAudioPending).length < AUDIO_QUEUE_LIMIT;
  return (
    <div className="h-full min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-360 space-y-3 px-4 py-4 sm:px-6">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span className="ms-auto">
            {t(ready ? "studio.audioReady" : "studio.audioUnavailable")}
          </span>
        </div>
        <div className="flex gap-1 lg:hidden">
          {(["create", "results"] as const).map((view) => (
            <Button
              key={view}
              variant={mobileView === view ? "secondary" : "ghost"}
              size="sm"
              onClick={() => setMobileView(view)}
            >
              {t(`studio.${view}`)}
            </Button>
          ))}
        </div>
        {error && (
          <p
            role="alert"
            className="rounded-xl border border-danger/30 p-3 text-sm text-danger"
          >
            {error}
          </p>
        )}
        <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_220px]">
          <form
            className={cn(
              "space-y-3 lg:block",
              mobileView === "results" && "hidden",
            )}
            onSubmit={(event) => {
              event.preventDefault();
              if (!canRun) return;
              try {
                audioQueue.enqueue(
                  { text: text.trim(), voice },
                  voices.find((item) => item.id === voice)?.name,
                );
                setError("");
              } catch (reason) {
                setError(errorText(reason, t("studio.audioUnavailable")));
              }
            }}
          >
            <section className="rounded-2xl border border-border/70 bg-card p-4">
              <label htmlFor="studio-script" className="text-sm font-medium">
                {t("studio.script")}
              </label>
              <textarea
                dir={textDirection(text)}
                id="studio-script"
                value={text}
                onChange={(event) => setText(event.target.value)}
                maxLength={4000}
                rows={10}
                placeholder={t("studio.scriptPlaceholder")}
                className="mt-3 w-full resize-y rounded-xl border border-border bg-background p-3 text-sm focus-visible:ring-2 focus-visible:ring-ring"
              />
              <p className="mt-1 text-end text-[11px] text-muted-foreground">
                {formatNumber(text.length)} / {formatNumber(4000)}
              </p>
            </section>
            <section className="space-y-3 rounded-2xl border border-border/70 bg-card p-4">
              <label
                htmlFor="studio-voice"
                className="block text-sm font-medium"
              >
                {t("studio.voice")}
              </label>
              <select
                id="studio-voice"
                value={voice}
                onChange={(event) => setVoice(event.target.value)}
                disabled={loading}
                className="w-full rounded-lg border border-border bg-background p-2 text-sm"
              >
                {voices.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
              <VoicePreview
                voice={voice}
                active={pageActive}
                disabled={loading || !ready}
              />
              <Button
                type="button"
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
              <p className="text-xs text-muted-foreground">
                {t("studio.englishHint")}
              </p>
              <details className="text-xs text-muted-foreground">
                <summary className="cursor-pointer">
                  {t("images.model")}
                </summary>
                <p className="mt-2">Pocket TTS</p>
              </details>
            </section>
            {!ready && !loading && (
              <div className="space-y-2 rounded-xl border border-border p-3 text-xs">
                <p>{t("studio.audioSetup")}</p>
                <Button type="button" size="xs" variant="outline" asChild>
                  <Link to="/brain/models">{t("studio.manageModels")}</Link>
                </Button>
                <Button
                  type="button"
                  size="xs"
                  variant="ghost"
                  onClick={() => setRetry((value) => value + 1)}
                >
                  {t("studio.refresh")}
                </Button>
              </div>
            )}
            <div className="sticky bottom-0 z-10 bg-background pb-3 pt-2">
              {" "}
              <Button
                type="submit"
                className="h-10 w-full disabled:bg-secondary disabled:text-muted-foreground disabled:opacity-100"
                disabled={!canRun}
              >
                {loading ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Mic2 className="size-4" />
                )}
                {t(active ? "images.addToQueue" : "studio.generateAudio")}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              {t("studio.audioQueueHint")}
            </p>
            {!!jobs.length && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="w-full lg:hidden"
                onClick={() => setMobileView("results")}
              >
                {t("studio.audioQueue")} · {jobs.filter(isAudioPending).length}
              </Button>
            )}
            {jobs.filter(isAudioPending).length >= AUDIO_QUEUE_LIMIT && (
              <p role="status" className="text-xs text-muted-foreground">
                {t("studio.audioQueueFull")}
              </p>
            )}
          </form>
          <div
            className={cn(
              "min-w-0 space-y-3 lg:block",
              mobileView === "create" && "hidden",
            )}
          >
            <AudioQueuePanel onChoose={choose} />
            <section className="overflow-hidden rounded-2xl border border-border/70 bg-card">
              <div className="flex items-center justify-between border-b border-border px-4 py-3 text-sm font-medium">
                {t("images.preview")}
                {selected && (
                  <span className="text-xs text-muted-foreground">
                    {selected.duration.toFixed(1)}s · WAV
                  </span>
                )}
              </div>
              {active && (
                <div
                  role="status"
                  className="flex items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted-foreground"
                >
                  <Loader2 className="size-3 animate-spin" />
                  {t(`images.job.${active.state}`)}
                </div>
              )}
              {selected ? (
                <div className="space-y-4 p-5">
                  <AudioPlayer
                    shortcutsEnabled={pageActive}
                    key={selected.id}
                    src={selected.audio_url}
                    duration={selected.duration}
                    label={t("studio.audioPreview")}
                  />
                  <p className="text-xs text-muted-foreground">
                    {voices.find((value) => value.id === selected.voice)
                      ?.name ||
                      (selected.voice.startsWith("custom:")
                        ? t("settings.voice.customVoice")
                        : selected.voice.replace(/_/g, " "))}
                  </p>
                  <p className="max-h-52 overflow-y-auto whitespace-pre-wrap text-sm leading-relaxed">
                    {selected.text}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <AudioExportMenu key={selected.id} clipId={selected.id} />
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setText(selected.text);
                        setVoice(selected.voice);
                        setMobileView("create");
                      }}
                    >
                      {t("images.reuseSettings")}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={deleting}
                      onClick={async () => {
                        if (
                          !(await confirmDialog(
                            t("studio.deleteAudioConfirm"),
                            {
                              confirmLabel: t("images.deleteGeneration"),
                              danger: true,
                            },
                          ))
                        )
                          return;
                        setDeleting(true);
                        try {
                          await audioClient.delete(selected.id);
                          setClips((prev) =>
                            prev.filter((clip) => clip.id !== selected.id),
                          );
                          setSelected(null);
                          const next = new URLSearchParams(params);
                          next.delete("clip");
                          setParams(next, { replace: true });
                        } catch (reason) {
                          setError(
                            errorText(reason, t("studio.audioUnavailable")),
                          );
                        } finally {
                          setDeleting(false);
                        }
                      }}
                    >
                      {t("images.deleteGeneration")}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex min-h-80 flex-col items-center justify-center gap-3 p-8 text-center">
                  <Headphones className="size-9 text-muted-foreground" />
                  <h2 className="text-[15px] font-medium">
                    {t("studio.audioCanvas")}
                  </h2>
                  <p className="max-w-sm text-sm text-muted-foreground">
                    {t("studio.audioCanvasHint")}
                  </p>
                </div>
              )}
            </section>
            <div className="xl:hidden">
              <AudioRecent clips={clips} onChoose={choose} voices={voices} />
            </div>
          </div>
          <aside className="hidden xl:block">
            <AudioRecent clips={clips} onChoose={choose} voices={voices} />
          </aside>
        </div>
      </div>
    </div>
  );
}
function AudioRecent({
  clips,
  onChoose,
  voices,
}: {
  voices: { id: string; name: string }[];
  clips: AudioClip[];
  onChoose: (clip: AudioClip) => void;
}) {
  const t = useT();
  return (
    <section className="rounded-2xl border border-border/70 bg-card p-3">
      <h2 className="mb-2 text-sm font-medium">{t("images.history")}</h2>
      <div className="max-h-[65dvh] space-y-2 overflow-y-auto">
        {!clips.length && (
          <p className="p-2 text-xs text-muted-foreground">
            {t("studio.noAudio")}
          </p>
        )}
        {clips.map((clip) => (
          <button
            key={clip.id}
            type="button"
            onClick={() => onChoose(clip)}
            className="block w-full rounded-xl border border-border p-3 text-start text-xs hover:bg-secondary focus-visible:ring-2 focus-visible:ring-ring"
          >
            <p className="line-clamp-2">{clip.text}</p>
            <p className="mt-2 text-muted-foreground">
              {voices.find((value) => value.id === clip.voice)?.name ||
                (clip.voice.startsWith("custom:")
                  ? t("settings.voice.customVoice")
                  : clip.voice.replace(/_/g, " "))}{" "}
              · {clip.duration.toFixed(1)}s
            </p>
          </button>
        ))}
      </div>
    </section>
  );
}

export function AudioStudio({ active = true }: { active?: boolean }) {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const mode = params.get("audioMode");
  const transcribing = mode === "transcribe";
  const enhancing = mode === "enhance";
  const [visited, setVisited] = useState(transcribing);
  useEffect(() => {
    if (transcribing) setVisited(true);
  }, [transcribing]);

  function selectMode(nextMode: "speech" | "transcribe" | "enhance") {
    const next = new URLSearchParams(params);
    if (nextMode === "speech") next.delete("audioMode");
    else next.set("audioMode", nextMode);
    if (enhancing || nextMode === "enhance") next.delete("clip");
    setParams(next, { replace: true });
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="mx-auto w-full max-w-360 px-4 pt-4 sm:px-6">
        <SegmentedControl
          ariaLabel={t("studio.audio")}
          value={enhancing ? "enhance" : transcribing ? "transcribe" : "speech"}
          onChange={(value) => {
            if (value !== "enhance" || !enhancing) selectMode(value);
          }}
          options={[
            { value: "speech", label: t("studio.textToSpeech") },
            { value: "transcribe", label: t("transcribe.title") },
            { value: "enhance", label: t("enhance.title") },
          ]}
        />
      </div>
      <div hidden={transcribing || enhancing} className="min-h-0 flex-1">
        <SpeechStudio active={active && !transcribing && !enhancing} />
      </div>
      {visited && (
        <div hidden={!transcribing} className="min-h-0 flex-1">
          <TranscriptionStudio active={active && transcribing} />
        </div>
      )}
      {enhancing && active && <AudioEnhanceStudio />}
    </div>
  );
}

import { confirmDialog } from "@/lib/appDialogs";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Download, Headphones, Loader2, Mic2 } from "lucide-react";
import { audioClient, type AudioClip } from "@/api/audioClient";
import { fetchVoiceSettings, fetchVoices } from "@/api/client";
import { canGenerateSpeech } from "@/lib/speechReadiness";
import { audioQueue } from "@/lib/audioQueue";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";

function Waveform({ src }: { src: string }) {
  const [peaks, setPeaks] = useState<number[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    let context: AudioContext | undefined;
    setPeaks([]);
    void fetch(src, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Audio unavailable");
        return response.arrayBuffer();
      })
      .then(async (data) => {
        if (controller.signal.aborted) return;
        context = new AudioContext();
        const decoded = await context.decodeAudioData(data);
        if (controller.signal.aborted) return;
        const samples = decoded.getChannelData(0);
        const values = Array.from({ length: 96 }, (_, bin) => {
          const start = Math.floor((bin * samples.length) / 96);
          const end = Math.floor(((bin + 1) * samples.length) / 96);
          let peak = 0;
          for (
            let i = start;
            i < end;
            i += Math.max(1, Math.floor((end - start) / 256))
          )
            peak = Math.max(peak, Math.abs(samples[i]));
          return peak;
        });
        setPeaks(values);
      })
      .catch(() => {})
      .finally(() => {
        void context?.close().catch(() => {});
      });
    return () => {
      controller.abort();
      void context?.close().catch(() => {});
    };
  }, [src]);
  return (
    <svg
      viewBox="0 0 480 100"
      aria-hidden="true"
      className="h-28 w-full text-primary"
    >
      {peaks.map((peak, index) => (
        <rect
          key={index}
          x={index * 5}
          y={50 - Math.max(1, peak * 48)}
          width="3"
          height={Math.max(2, peak * 96)}
          rx="1.5"
          fill="currentColor"
        />
      ))}
    </svg>
  );
}

export function AudioStudio() {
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
  const seenErrors = useRef(
    new Set(jobs.filter((job) => job.state === "failed").map((job) => job.id)),
  );
  const active = jobs.find((job) =>
    ["waiting", "running", "cancelling"].includes(job.state),
  );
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
        setVoice((current) => current || settings.voice);
        setVoices([
          ...choices.builtin.map((id) => ({
            id,
            name: id.replace(/_/g, " "),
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
        if (!controller.signal.aborted) setError(reason.message);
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
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [clipId]);
  useEffect(() => {
    const failures = jobs.filter(
      (job) => job.state === "failed" && !seenErrors.current.has(job.id),
    );
    failures.forEach((job) => seenErrors.current.add(job.id));
    if (failures.length)
      setError(
        failures[failures.length - 1].error || t("studio.audioUnavailable"),
      );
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
    jobs.filter((job) =>
      ["waiting", "running", "cancelling"].includes(job.state),
    ).length < 12;
  return (
    <div className="h-full min-h-0 overflow-y-auto">
      <div className="mx-auto max-w-360 space-y-3 px-4 py-4 sm:px-6">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Mic2 className="size-4" />
          {t("studio.textToSpeech")}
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
                audioQueue.enqueue({ text: text.trim(), voice });
                setError("");
                setMobileView("results");
              } catch (reason) {
                setError(
                  reason instanceof Error
                    ? reason.message
                    : t("studio.audioUnavailable"),
                );
              }
            }}
          >
            <section className="rounded-2xl border border-border/70 bg-card p-4">
              <label htmlFor="studio-script" className="text-sm font-medium">
                {t("studio.script")}
              </label>
              <textarea
                id="studio-script"
                value={text}
                onChange={(event) => setText(event.target.value)}
                maxLength={4000}
                rows={10}
                placeholder={t("studio.scriptPlaceholder")}
                className="mt-3 w-full resize-y rounded-xl border border-border bg-background p-3 text-sm focus-visible:ring-2 focus-visible:ring-ring"
              />
              <p className="mt-1 text-end text-[11px] text-muted-foreground">
                {text.length.toLocaleString()} / 4,000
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
            <Button type="submit" className="w-full" disabled={!canRun}>
              {loading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Mic2 className="size-4" />
              )}
              {t(active ? "images.addToQueue" : "studio.generateAudio")}
            </Button>
          </form>
          <div
            className={cn(
              "min-w-0 space-y-3 lg:block",
              mobileView === "create" && "hidden",
            )}
          >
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
                  <Waveform src={selected.audio_url} />
                  <audio
                    key={selected.id}
                    controls
                    preload="metadata"
                    src={selected.audio_url}
                    className="w-full"
                    aria-label={t("studio.audioPreview")}
                    onError={() => setError(t("studio.audioUnavailable"))}
                  />
                  <p className="text-xs text-muted-foreground">
                    {selected.voice.replace(/_/g, " ")}
                  </p>
                  <p className="max-h-52 overflow-y-auto whitespace-pre-wrap text-sm leading-relaxed">
                    {selected.text}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button asChild variant="outline" size="sm">
                      <a href={`${selected.audio_url}?download=true`}>
                        <Download className="size-4" />
                        {t("images.download")}
                      </a>
                    </Button>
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
                            reason instanceof Error
                              ? reason.message
                              : t("studio.audioUnavailable"),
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
                  <Headphones className="size-10 text-primary" />
                  <h2 className="text-lg font-medium">
                    {t("studio.audioCanvas")}
                  </h2>
                  <p className="max-w-sm text-sm text-muted-foreground">
                    {t("studio.audioCanvasHint")}
                  </p>
                </div>
              )}
            </section>
            <div className="xl:hidden">
              <AudioRecent clips={clips} onChoose={choose} />
            </div>
          </div>
          <aside className="hidden xl:block">
            <AudioRecent clips={clips} onChoose={choose} />
          </aside>
        </div>
      </div>
    </div>
  );
}
function AudioRecent({
  clips,
  onChoose,
}: {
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
              {clip.voice.replace(/_/g, " ")} · {clip.duration.toFixed(1)}s
            </p>
          </button>
        ))}
      </div>
    </section>
  );
}

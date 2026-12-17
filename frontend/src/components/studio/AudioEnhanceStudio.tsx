import { useEffect, useRef, useState } from "react";
import { Loader2, Upload, WandSparkles } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import {
  audioClient,
  type AudioClip,
  type NoiseReduction,
} from "@/api/audioClient";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
import { AudioExportMenu } from "./AudioExportMenu";

const noiseLevels = ["off", "light", "medium", "strong"] as const;
const panel = "min-w-0 space-y-4 rounded-2xl border border-border bg-card p-4";
const select =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm";

function Comparison({
  clip,
  originalUrl,
}: {
  clip: AudioClip;
  originalUrl: string;
}) {
  const t = useT();
  const [version, setVersion] = useState<"original" | "enhanced">("enhanced");
  const position = useRef(0);
  const [seek, setSeek] = useState({ time: 0 });

  return (
    <div className="space-y-4">
      <div
        role="group"
        aria-label={t("enhance.compare")}
        className="flex gap-1"
      >
        {(["original", "enhanced"] as const).map((item) => (
          <Button
            key={item}
            size="sm"
            variant={version === item ? "secondary" : "ghost"}
            aria-pressed={version === item}
            onClick={() => {
              if (item === version) return;
              setSeek({ time: position.current });
              setVersion(item);
            }}
          >
            {t(`enhance.${item}`)}
          </Button>
        ))}
      </div>
      <AudioPlayer
        key={version}
        src={version === "original" ? originalUrl : clip.audio_url}
        duration={clip.duration}
        previewPosition={seek}
        analyzeWaveform={false}
        onTimeChange={(time) => {
          position.current = time;
        }}
        label={t(`enhance.${version}`)}
      />
      <AudioExportMenu clipId={clip.id} />
    </div>
  );
}

export function AudioEnhanceStudio() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const clipId = params.get("clip");
  const [clips, setClips] = useState<AudioClip[]>([]);
  const [more, setMore] = useState(false);
  const [loadingLibrary, setLoadingLibrary] = useState(true);
  const [libraryError, setLibraryError] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [noise, setNoise] = useState<NoiseReduction>("medium");
  const [normalize, setNormalize] = useState(true);
  const [result, setResult] = useState<AudioClip | null>(null);
  const [busy, setBusy] = useState(false);
  const [skipped, setSkipped] = useState(false);
  const [error, setError] = useState("");
  const [restoring, setRestoring] = useState(false);
  const [restoreError, setRestoreError] = useState(false);
  const task = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const loadedClip = useRef<string | null>(null);

  async function loadClips(offset: number, signal: AbortSignal) {
    setLoadingLibrary(true);
    setLibraryError(false);
    try {
      const page = await audioClient.history(offset, signal);
      if (signal.aborted) return;
      setClips((current) =>
        offset
          ? [
              ...current,
              ...page.items.filter(
                (clip) => !current.some((item) => item.id === clip.id),
              ),
            ]
          : page.items,
      );
      setMore(page.more);
    } catch {
      if (!signal.aborted) setLibraryError(true);
    } finally {
      if (!signal.aborted) setLoadingLibrary(false);
    }
  }

  const library = useRef<AbortController | null>(null);
  useEffect(() => {
    library.current = new AbortController();
    void loadClips(0, library.current.signal);
    return () => {
      library.current?.abort();
      task.current?.abort();
    };
  }, []);

  useEffect(() => {
    setRestoreError(false);
    if (!clipId || loadedClip.current === clipId) {
      setRestoring(false);
      return;
    }
    loadedClip.current = null;
    const controller = new AbortController();
    setRestoring(true);
    setError("");
    setSkipped(false);
    setResult(null);
    void audioClient
      .detail(clipId, controller.signal)
      .then((clip) => {
        if (controller.signal.aborted) return;
        if (clip.original_url) {
          loadedClip.current = clip.id;
          setResult(clip);
        } else setRestoreError(true);
      })
      .catch(() => {
        if (!controller.signal.aborted) setRestoreError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setRestoring(false);
      });
    return () => controller.abort();
  }, [clipId]);

  async function enhance() {
    const source = file || sourceId;
    if (!source || task.current) return;
    const controller = new AbortController();
    task.current = controller;
    setBusy(true);
    setError("");
    try {
      const clip = await audioClient.enhance(
        source,
        noise,
        normalize,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      loadedClip.current = clip.id;
      setResult(clip);
      setSkipped(normalize && !clip.normalized);
      const next = new URLSearchParams(params);
      next.set("clip", clip.id);
      setParams(next, { replace: true });
      setClips((previous) => [clip, ...previous]);
    } catch (error) {
      if (!controller.signal.aborted)
        setError(error instanceof Error ? error.message : t("enhance.error"));
    } finally {
      if (task.current === controller) {
        task.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto grid w-full max-w-360 content-start gap-4 px-4 py-4 sm:px-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <form
          className={panel}
          onSubmit={(event) => {
            event.preventDefault();
            void enhance();
          }}
        >
          <fieldset disabled={busy} className="min-w-0 space-y-4">
            <div className="space-y-2">
              <input
                ref={input}
                type="file"
                accept="audio/*,.m4a,.flac,.ogg,.opus,.wav"
                className="hidden"
                onChange={(event) => {
                  const selected = event.currentTarget.files?.[0];
                  if (!selected) return;
                  setSourceId("");
                  setFile(selected);
                }}
              />
              <Button
                type="button"
                variant="outline"
                className="w-full"
                onClick={() => input.current?.click()}
              >
                <Upload className="size-4" />
                <span className="truncate">
                  {file?.name || t("enhance.upload")}
                </span>
              </Button>
              <p className="text-xs text-muted-foreground">
                {t("enhance.uploadLimit")}
              </p>
            </div>
            <label className="block space-y-1.5 text-sm">
              <span>{t("transcribe.savedClip")}</span>
              <select
                className={select}
                value={sourceId}
                onChange={(event) => {
                  setSourceId(event.currentTarget.value);
                  setFile(null);
                  if (input.current) input.current.value = "";
                }}
              >
                <option value="">{t("transcribe.chooseClip")}</option>
                {clips.map((clip) => (
                  <option key={clip.id} value={clip.id}>
                    {clip.text}
                  </option>
                ))}
              </select>
            </label>
            {(more || libraryError) && (
              <Button
                type="button"
                variant="ghost"
                size="xs"
                disabled={loadingLibrary || busy}
                onClick={() => {
                  if (library.current)
                    void loadClips(
                      libraryError ? 0 : clips.length,
                      library.current.signal,
                    );
                }}
              >
                {t(
                  libraryError
                    ? "enhance.retryLibrary"
                    : "transcribe.moreClips",
                )}
              </Button>
            )}
            <label className="block space-y-1.5 text-sm">
              <span>{t("enhance.noiseReduction")}</span>
              <select
                className={select}
                value={noise}
                onChange={(event) => {
                  const value = noiseLevels.find(
                    (level) => level === event.target.value,
                  );
                  if (value) setNoise(value);
                }}
              >
                {noiseLevels.map((level) => (
                  <option key={level} value={level}>
                    {t(`enhance.noise.${level}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={normalize}
                onChange={(event) => setNormalize(event.target.checked)}
              />
              {t("enhance.normalize")}
            </label>
          </fieldset>
          {busy ? (
            <div className="flex items-center justify-between gap-2">
              <span
                role="status"
                className="flex items-center gap-2 text-sm text-muted-foreground"
              >
                <Loader2 className="size-4 animate-spin" />
                {t("enhance.processing")}
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => task.current?.abort()}
              >
                {t("common.cancel")}
              </Button>
            </div>
          ) : (
            <Button
              type="submit"
              className="w-full"
              disabled={
                restoring ||
                (!file && !sourceId) ||
                (noise === "off" && !normalize)
              }
            >
              <WandSparkles className="size-4" />
              {t("enhance.submit")}
            </Button>
          )}
          {(error || restoreError) && (
            <p role="alert" className="text-sm text-destructive">
              {error || t("enhance.restoreError")}
            </p>
          )}
        </form>
        {(result?.original_url || restoring) && (
          <section className={panel}>
            <h2 className="text-sm font-medium">{t("enhance.compare")}</h2>
            {restoring && (
              <Loader2
                aria-label={t("enhance.loading")}
                className="size-4 animate-spin"
              />
            )}
            {result?.original_url && (
              <Comparison
                key={result.id}
                clip={result}
                originalUrl={result.original_url}
              />
            )}
            {skipped && (
              <p className="text-sm text-muted-foreground">
                {t("enhance.normalizationSkipped")}
              </p>
            )}
          </section>
        )}
      </div>
    </div>
  );
}

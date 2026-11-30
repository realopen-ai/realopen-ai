import { useEffect, useRef, useState } from "react";
import { Check, Loader2, Pencil, Play, Square, Trash2 } from "lucide-react";
import { voiceClient, type VoiceCatalog } from "@/api/voiceClient";
import { studioScheduler } from "@/lib/studioScheduler";
import { confirmDialog } from "@/lib/appDialogs";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";
import type { VoiceChoice } from "@/api/client";

export function VoicePreview({
  voice,
  active = true,
  disabled = false,
}: {
  voice: string;
  active?: boolean;
  disabled?: boolean;
}) {
  const t = useT();
  const [catalog, setCatalog] = useState<VoiceCatalog | null>(null);
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<
    "idle" | "waiting" | "preparing" | "playing"
  >("idle");
  const [prepared, setPrepared] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const audio = useRef<HTMLAudioElement>(null);
  const operation = useRef<AbortController | null>(null);
  const url = useRef("");
  const live = useRef(active);
  const current = useRef(voice);
  current.current = voice;
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    void voiceClient
      .catalog(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setCatalog(value);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [active, refresh, voice]);
  useEffect(() => {
    const changed = () => setRefresh((value) => value + 1);
    window.addEventListener("realopen-voices-changed", changed);
    return () => window.removeEventListener("realopen-voices-changed", changed);
  }, []);
  useEffect(() => {
    live.current = active;
    setError("");
    setPrepared(false);
    setPhase("idle");
    const element = audio.current;
    return () => {
      live.current = false;
      operation.current?.abort();
      element?.pause();
      element?.removeAttribute("src");
      element?.load();
      if (url.current) URL.revokeObjectURL(url.current);
      url.current = "";
    };
  }, [voice, active]);
  useEffect(() => {
    const stopOther = (event: Event) => {
      if ((event as CustomEvent).detail !== audio.current)
        audio.current?.pause();
    };
    window.addEventListener("realopen-audio-start", stopOther);
    return () => window.removeEventListener("realopen-audio-start", stopOther);
  }, []);
  const entry = catalog?.voices.find((value) => value.voice === voice);
  const ready = prepared || entry?.status === "ready";
  const busy = phase === "waiting" || phase === "preparing";
  async function run(preview: boolean) {
    if (busy || disabled || !voice || !active) return;
    if (preview && phase === "playing") {
      audio.current?.pause();
      setPhase("idle");
      return;
    }
    if (preview && url.current) {
      setError("");
      try {
        await audio.current?.play();
        if (live.current) setPhase("playing");
      } catch {
        if (live.current) setError(t("settings.voice.previewPlay"));
      }
      return;
    }
    const selected = voice;
    const controller = new AbortController();
    operation.current = controller;
    setError("");
    setPhase("waiting");
    try {
      await studioScheduler.run(async () => {
        controller.signal.throwIfAborted();
        setPhase("preparing");
        if (preview) {
          const blob = await voiceClient.preview(selected, controller.signal);
          controller.signal.throwIfAborted();
          url.current = URL.createObjectURL(blob);
          if (audio.current) audio.current.src = url.current;
        } else await voiceClient.prepare(selected, controller.signal);
      }, controller.signal);
      if (controller.signal.aborted || current.current !== selected) return;
      setPrepared(true);
      setRefresh((value) => value + 1);
      setPhase("idle");
      if (preview && audio.current) {
        try {
          await audio.current.play();
          if (live.current && !controller.signal.aborted) setPhase("playing");
        } catch {
          if (live.current && !controller.signal.aborted)
            setError(t("settings.voice.previewPlay"));
        }
      }
    } catch (reason) {
      if (!controller.signal.aborted)
        setError(
          reason instanceof Error
            ? reason.message
            : t("settings.voice.prepareError"),
        );
    } finally {
      if (operation.current === controller) {
        operation.current = null;
        if (!controller.signal.aborted)
          setPhase((value) => (value === "playing" ? value : "idle"));
      }
    }
  }
  return (
    <div className="space-y-2">
      <audio
        ref={audio}
        className="hidden"
        onPlay={(event) =>
          window.dispatchEvent(
            new CustomEvent("realopen-audio-start", {
              detail: event.currentTarget,
            }),
          )
        }
        onEnded={() => setPhase("idle")}
        onPause={() =>
          setPhase((value) => (value === "playing" ? "idle" : value))
        }
        onError={() => setError(t("settings.voice.previewError"))}
      />
      <p
        role="status"
        className="flex items-center gap-1.5 text-[11px] text-muted-foreground"
      >
        {busy ? (
          <Loader2 className="size-3 animate-spin" />
        ) : ready ? (
          <Check className="size-3 text-emerald-500" />
        ) : (
          <span className="size-1.5 rounded-full bg-muted-foreground/50" />
        )}
        {t(
          phase === "waiting"
            ? "settings.voice.previewWaiting"
            : phase === "preparing"
              ? "settings.voice.preparing"
              : ready
                ? "settings.voice.ready"
                : entry?.status === "needs_preparation"
                  ? "settings.voice.needsPreparation"
                  : "settings.voice.checkReadiness",
        )}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="xs"
          disabled={disabled || busy || !voice}
          onClick={() => void run(true)}
        >
          {phase === "playing" ? <Square /> : <Play />}
          {t(
            phase === "playing"
              ? "settings.voice.stopPreview"
              : "settings.voice.preview",
          )}
        </Button>
        {!ready && (
          <Button
            type="button"
            variant="ghost"
            size="xs"
            disabled={disabled || busy || !voice}
            onClick={() => void run(false)}
          >
            {t(
              error ? "settings.voice.retryPrepare" : "settings.voice.prepare",
            )}
          </Button>
        )}
        {busy && (
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => {
              operation.current?.abort();
              operation.current = null;
              setPhase("idle");
            }}
          >
            {t("workspace.cancel")}
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" className="text-xs leading-relaxed text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

export function CustomVoices({
  voices,
  disabled,
  onChanged,
}: {
  voices: VoiceChoice[];
  disabled: boolean;
  onChanged: () => Promise<void>;
}) {
  const t = useT();
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [supported, setSupported] = useState<boolean | null>(null);
  const [check, setCheck] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void voiceClient
      .catalog(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted)
          setSupported(value.management_available);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [check]);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  async function change(run: () => Promise<void>) {
    if (busy || disabled || supported !== true) return;
    setBusy(true);
    setError("");
    try {
      await run();
      if (mounted.current) {
        setEditing(null);
        await onChanged();
      }
    } catch (reason) {
      if (mounted.current)
        setError(
          reason instanceof Error
            ? reason.message
            : t("settings.voice.prepareError"),
        );
    } finally {
      if (mounted.current) setBusy(false);
    }
  }
  if (!voices.length) return null;
  return (
    <section className="space-y-2 rounded-xl border border-border/60 p-3">
      <h3 className="text-xs font-medium">{t("settings.voice.myVoices")}</h3>
      <p className="text-[11px] text-muted-foreground">
        {t("settings.voice.manageHelp")}
      </p>
      {supported === false && (
        <p role="status" className="text-xs text-muted-foreground">
          {t("settings.voice.restartManagement")}
        </p>
      )}
      {voices.map((voice) => (
        <div
          key={voice.id}
          className="flex flex-wrap items-center gap-2 rounded-lg bg-secondary/40 p-2"
        >
          {editing === voice.id ? (
            <>
              <input
                autoFocus
                maxLength={80}
                value={name}
                aria-label={t("settings.voice.voiceName")}
                onChange={(event) => setName(event.target.value)}
                className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1.5 text-sm"
                onKeyDown={(event) => {
                  if (event.key === "Enter" && name.trim()) {
                    event.preventDefault();
                    void change(() =>
                      voiceClient.rename(voice.id, name.trim()),
                    );
                  }
                  if (event.key === "Escape") setEditing(null);
                }}
              />
              <Button
                size="xs"
                disabled={
                  busy || disabled || supported !== true || !name.trim()
                }
                onClick={() =>
                  void change(() => voiceClient.rename(voice.id, name.trim()))
                }
              >
                {t("settings.voice.saveChanges")}
              </Button>
              <Button
                size="xs"
                variant="ghost"
                disabled={busy}
                onClick={() => setEditing(null)}
              >
                {t("workspace.cancel")}
              </Button>
            </>
          ) : (
            <>
              <span className="min-w-0 flex-1 break-words text-xs">
                {voice.name}
              </span>
              <Button
                size="icon-sm"
                variant="ghost"
                disabled={busy || disabled || supported !== true}
                aria-label={t("settings.voice.renameVoice")}
                onClick={() => {
                  setEditing(voice.id);
                  setName(voice.name);
                  setError("");
                }}
              >
                <Pencil />
              </Button>
              <Button
                size="icon-sm"
                variant="ghost"
                disabled={busy || disabled || supported !== true}
                aria-label={t("settings.voice.deleteVoice")}
                onClick={async () => {
                  if (
                    await confirmDialog(
                      t("settings.voice.deleteVoiceConfirm", {
                        name: voice.name,
                      }),
                      {
                        danger: true,
                        confirmLabel: t("settings.voice.deleteVoice"),
                      },
                    )
                  )
                    void change(() => voiceClient.delete(voice.id));
                }}
              >
                <Trash2 className="text-danger" />
              </Button>
            </>
          )}
        </div>
      ))}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {supported !== true && (
        <Button
          variant="ghost"
          size="xs"
          onClick={() => setCheck((value) => value + 1)}
        >
          {t("studio.refresh")}
        </Button>
      )}
      {busy && <Loader2 className="size-4 animate-spin" />}
    </section>
  );
}

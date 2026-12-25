import { Select } from "@/components/ui/select";
import { mediaPreviewUrl } from "@/lib/mediaPreviewUrl";
import { handleAudioShortcut } from "@/lib/audioShortcuts";
import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type ReactElement,
  type RefObject,
} from "react";
import { Play, Pause, Volume2, VolumeX, Loader2 } from "lucide-react";
import { AudioPlayback, audioTime } from "@/lib/audioPlayback";
import { useT } from "@/store/settingsStore";
import { Button } from "./button";
import { Tooltip, TooltipTrigger, TooltipContent } from "./tooltip";
import "./audio-player.css";

export function PlayerTooltip({
  label,
  shortcut,
  children,
}: {
  label: string;
  shortcut?: string;
  children: ReactElement;
}) {
  return (
    <Tooltip delayDuration={300}>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent className="flex items-center gap-2">
        <span>{label}</span>
        {shortcut && (
          <kbd
            dir="ltr"
            className="rounded border border-current/20 px-1.5 py-0.5 text-[11px] opacity-70"
          >
            {shortcut}
          </kbd>
        )}
      </TooltipContent>
    </Tooltip>
  );
}

function Waveform({
  src,
  progress,
  ready,
  duration,
  current,
  onSeek,
  analyze,
}: {
  src: string;
  progress: number;
  ready: boolean;
  duration: number;
  current: number;
  onSeek: (value: number) => void;
  analyze: boolean;
}) {
  const [peaks, setPeaks] = useState<number[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    let context: AudioContext | undefined;
    setPeaks([]);
    if (!analyze || !src) return;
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
  }, [src, analyze]);
  const t = useT();
  const clip = useId();
  return (
    <div className="relative rounded-xl bg-background/40 focus-within:ring-2 focus-within:ring-ring/50">
      <svg
        viewBox="0 0 480 100"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="h-28 w-full"
      >
        <defs>
          <clipPath id={clip}>
            <rect width={480 * progress} height="100" />
          </clipPath>
        </defs>
        <g className="text-muted-foreground/30">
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
        </g>
        <g className="text-primary" clipPath={`url(#${clip})`}>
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
        </g>
        {!peaks.length && (
          <line x1="0" x2="480" y1="50" y2="50" className="stroke-border" />
        )}
      </svg>
      <PlayerTooltip label={t("studio.player.seekWaveform")}>
        <input
          type="range"
          dir="ltr"
          min="0"
          max={duration || 1}
          step="0.1"
          value={Math.min(current, duration)}
          disabled={!ready}
          aria-label={t("studio.player.seekWaveform")}
          aria-valuetext={`${audioTime(current)} / ${audioTime(duration)}`}
          onChange={(event) => onSeek(Number(event.target.value))}
          className="absolute inset-0 h-full w-full cursor-pointer opacity-0 disabled:cursor-default"
        />
      </PlayerTooltip>
    </div>
  );
}

function SkipTen({ forward = false }: { forward?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
      <g transform={forward ? "translate(24 0) scale(-1 1)" : undefined}>
        <path
          d="M6.343 7.343A8 8 0 1 1 4 13M6.343 3.343v4h4"
          stroke="currentColor"
          strokeWidth="1.65"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
      <text
        x="12"
        y="16.5"
        textAnchor="middle"
        fill="currentColor"
        fontSize="8.5"
        fontWeight="650"
        fontFamily="inherit"
      >
        10
      </text>
    </svg>
  );
}

export function AudioPlayer({
  src,
  duration = 0,
  label,
  shortcutsEnabled = true,
  previewStart = 0,
  previewEnd = null,
  previewPosition,
  analyzeWaveform = true,
  onTimeChange,
}: {
  shortcutsEnabled?: boolean;
  previewStart?: number;
  previewEnd?: number | null;
  previewPosition?: { time: number };
  analyzeWaveform?: boolean;
  onTimeChange?: (seconds: number) => void;
  src: string;
  duration?: number;
  label: string;
}) {
  const mediaSrc = mediaPreviewUrl(src, window.location.origin);
  const media = useRef<HTMLAudioElement>(null);
  const [player] = useState(() => new AudioPlayback());
  const state = useSyncExternalStore(player.subscribe, player.snapshot);
  useEffect(() => {
    if (media.current) player.attach(media.current, duration);
    return () => player.detach();
  }, [player, mediaSrc, duration]);
  useEffect(() => {
    player.setRange(previewStart, previewEnd, previewPosition?.time);
  }, [player, mediaSrc, previewStart, previewEnd, previewPosition]);
  usePlaybackShortcuts(player, shortcutsEnabled, media);
  useEffect(() => {
    const stopOther = (event: Event) => {
      if ((event as CustomEvent).detail !== media.current)
        media.current?.pause();
    };
    window.addEventListener("realopen-audio-start", stopOther);
    return () => window.removeEventListener("realopen-audio-start", stopOther);
  }, []);
  const progress =
    state.duration > 0 ? Math.min(1, state.current / state.duration) : 0;
  return (
    <section
      aria-label={label}
      aria-keyshortcuts={
        shortcutsEnabled
          ? "Space ArrowLeft ArrowRight ArrowUp ArrowDown M"
          : undefined
      }
      className="space-y-3"
    >
      <audio
        ref={media}
        onSeeked={(event) => onTimeChange?.(event.currentTarget.currentTime)}
        onPause={(event) => onTimeChange?.(event.currentTarget.currentTime)}
        onTimeUpdate={(event) =>
          onTimeChange?.(event.currentTarget.currentTime)
        }
        onPlay={(event) =>
          window.dispatchEvent(
            new CustomEvent("realopen-audio-start", {
              detail: event.currentTarget,
            }),
          )
        }
        src={mediaSrc}
        preload="metadata"
        className="hidden"
        aria-hidden="true"
      />
      <Waveform
        src={mediaSrc || ""}
        analyze={analyzeWaveform}
        progress={progress}
        ready={state.ready && !state.failed}
        duration={state.duration}
        current={state.current}
        onSeek={(value) => player.seek(value)}
      />
      <PlaybackControls player={player} shortcutsEnabled={shortcutsEnabled} />
    </section>
  );
}

export function usePlaybackShortcuts(
  player: AudioPlayback,
  enabled: boolean,
  media?: RefObject<HTMLMediaElement | null>,
) {
  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const dialogs = document.querySelectorAll(
        '[role="dialog"], dialog[open]',
      );
      const topDialog = dialogs.item(dialogs.length - 1);
      const blockingMenu = document.querySelector(
        '[role="alertdialog"], [role="menu"], [role="listbox"]',
      );
      handleAudioShortcut(event, player, {
        enabled: !document.hidden,
        typing: !!target?.closest(
          'input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="slider"], [role="combobox"], [role="spinbutton"], [role="menuitem"]',
        ),
        modalOpen:
          !!blockingMenu ||
          (!!topDialog &&
            (!media?.current || !topDialog.contains(media.current))),
        nativeSpace: !!target?.closest('button, a[href], [role="button"]'),
      });
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [player, enabled, media]);
}

export function PlaybackControls({
  player,
  shortcutsEnabled = true,
  extraControls,
  seekLabel,
  errorLabel,
  overlay = false,
}: {
  player: AudioPlayback;
  shortcutsEnabled?: boolean;
  extraControls?: ReactElement;
  seekLabel?: string;
  errorLabel?: string;
  overlay?: boolean;
}) {
  const t = useT();
  const state = useSyncExternalStore(player.subscribe, player.snapshot);
  const volume = state.muted ? 0 : state.volume;
  const progress =
    state.duration > 0 ? Math.min(1, state.current / state.duration) : 0;
  return (
    <div className="space-y-2">
      <div
        className={
          overlay
            ? "rounded-xl bg-transparent p-0 text-white"
            : "rounded-xl border border-border/70 bg-background/50 p-3"
        }
      >
        <div
          className={
            overlay
              ? "studio-player-row flex flex-nowrap items-center gap-1"
              : "flex flex-wrap items-center gap-2.5"
          }
        >
          <PlayerTooltip
            label={t(
              state.playing || state.waiting
                ? "studio.player.pause"
                : "studio.player.play",
            )}
            shortcut={t("studio.player.spaceKey")}
          >
            <Button
              type="button"
              size="icon-lg"
              className={
                overlay ? "size-8 rounded-full [&_svg]:size-4" : "rounded-full"
              }
              disabled={state.failed}
              aria-label={t(
                state.playing || state.waiting
                  ? "studio.player.pause"
                  : "studio.player.play",
              )}
              onClick={() => void player.toggle()}
            >
              {state.waiting ? (
                <Loader2 className="animate-spin" />
              ) : state.playing ? (
                <Pause fill="currentColor" />
              ) : (
                <Play fill="currentColor" />
              )}
            </Button>
          </PlayerTooltip>
          <PlayerTooltip label={t("studio.player.back")} shortcut={"←"}>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              disabled={!state.ready || state.failed}
              aria-label={t("studio.player.back")}
              className={
                overlay
                  ? "studio-player-skip size-7 rounded-full [&_svg]:size-6"
                  : "size-9 rounded-full [&_svg]:size-7"
              }
              onClick={() => player.skip(-10)}
            >
              <SkipTen />
            </Button>
          </PlayerTooltip>
          <PlayerTooltip label={t("studio.player.forward")} shortcut={"→"}>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              disabled={!state.ready || state.failed}
              aria-label={t("studio.player.forward")}
              className={
                overlay
                  ? "studio-player-skip size-7 rounded-full [&_svg]:size-6"
                  : "size-9 rounded-full [&_svg]:size-7"
              }
              onClick={() => player.skip(10)}
            >
              <SkipTen forward />
            </Button>
          </PlayerTooltip>
          <span
            className="studio-player-time whitespace-nowrap text-[11px] tabular-nums text-muted-foreground"
            dir="ltr"
          >
            {audioTime(state.current)}
            <span className="studio-player-duration">
              {" "}
              <span className="opacity-50">/</span> {audioTime(state.duration)}
            </span>
          </span>
          <div
            className={
              overlay
                ? "studio-player-options ms-auto flex shrink-0 items-center gap-1"
                : "ms-auto flex items-center gap-2"
            }
          >
            <PlayerTooltip label={t("studio.player.speed")}>
              <span className="inline-flex">
                <Select
                  size="sm"
                  aria-label={t("studio.player.speed")}
                  value={state.rate}
                  onValueChange={(rate) => player.setRate(rate)}
                  className="studio-player-speed h-7 w-auto gap-1 rounded-md bg-card px-1.5 text-[11px] text-muted-foreground"
                  options={[0.5, 0.75, 1, 1.25, 1.5, 2].map((rate) => ({
                    value: rate,
                    label: `${rate}×`,
                  }))}
                />
              </span>
            </PlayerTooltip>
            {overlay ? (
              <div
                className="studio-overlay-volume"
                role="group"
                aria-label={t("studio.player.volume")}
              >
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t(
                    volume === 0
                      ? "studio.player.unmute"
                      : "studio.player.mute",
                  )}
                  aria-pressed={state.muted}
                  onClick={() => player.mute()}
                >
                  {volume === 0 ? <VolumeX /> : <Volume2 />}
                </Button>
                <div className="studio-video-volume-popover">
                  <span className="text-[11px] tabular-nums">
                    {Math.round(volume * 100)}%
                  </span>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.01"
                    value={volume}
                    aria-label={t("studio.player.volume")}
                    aria-orientation="vertical"
                    aria-valuetext={`${Math.round(volume * 100)}%`}
                    className="studio-video-volume-range"
                    style={
                      { "--audio-fill": `${volume * 100}%` } as CSSProperties
                    }
                    onChange={(event) =>
                      player.setVolume(Number(event.target.value))
                    }
                  />
                </div>
              </div>
            ) : (
              <PlayerTooltip
                label={t(
                  volume === 0 ? "studio.player.unmute" : "studio.player.mute",
                )}
                shortcut="M"
              >
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t(
                    volume === 0
                      ? "studio.player.unmute"
                      : "studio.player.mute",
                  )}
                  aria-pressed={state.muted}
                  onClick={() => player.mute()}
                >
                  {volume === 0 ? <VolumeX /> : <Volume2 />}
                </Button>
              </PlayerTooltip>
            )}
            <PlayerTooltip
              label={`${t("studio.player.volume")} · ${Math.round(volume * 100)}%`}
              shortcut={"↑ ↓"}
            >
              <input
                className="studio-player-volume studio-audio-range hidden w-16 sm:block"
                type="range"
                dir="ltr"
                min="0"
                max="1"
                step="0.01"
                value={volume}
                aria-label={t("studio.player.volume")}
                aria-valuetext={`${Math.round(volume * 100)}%`}
                onChange={(event) =>
                  player.setVolume(Number(event.target.value))
                }
                style={{ "--audio-fill": `${volume * 100}%` } as CSSProperties}
              />
            </PlayerTooltip>
            {extraControls}
          </div>
        </div>
        <PlayerTooltip label={seekLabel || t("studio.player.seek")}>
          <input
            className="studio-audio-range mt-3 w-full"
            type="range"
            dir="ltr"
            min="0"
            max={state.duration || 1}
            step="0.1"
            value={Math.min(state.current, state.duration)}
            disabled={!state.ready || state.failed}
            aria-label={seekLabel || t("studio.player.seek")}
            aria-valuetext={`${audioTime(state.current)} / ${audioTime(state.duration)}`}
            onChange={(event) => player.seek(Number(event.target.value))}
            style={{ "--audio-fill": `${progress * 100}%` } as CSSProperties}
          />
        </PlayerTooltip>
      </div>
      {shortcutsEnabled && !overlay && (
        <p className="text-center text-[11px] leading-relaxed text-muted-foreground">
          {t("studio.player.shortcuts")}
        </p>
      )}
      {state.failed && (
        <p role="alert" className="text-xs text-danger">
          {errorLabel || t("studio.player.error")}
        </p>
      )}
    </div>
  );
}

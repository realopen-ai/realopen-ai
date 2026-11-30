import {
  useId,
  useRef,
  useState,
  type PointerEvent,
  type KeyboardEvent,
} from "react";
import { Scissors } from "lucide-react";
import {
  type ConverterSource,
  type ConvertOptions,
} from "@/api/converterClient";
import {
  moveTrimBoundary,
  previewTrimRange,
  trimBoundaryFrame,
  trimError,
  type TrimEdge,
} from "@/lib/trimRange";
import { audioTime } from "@/lib/audioPlayback";
import { TrimFilmstrip } from "./TrimFilmstrip";
import { useT } from "@/store/settingsStore";
const field =
  "w-full min-w-0 rounded-md border border-border/70 bg-background/70 px-2 py-1.5 text-[11px] tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring";
export function TrimControls({
  source,
  src,
  active,
  options,
  enabled,
  onEnabledChange,
  onChange,
  onPreviewSeek,
}: {
  source: ConverterSource;
  src?: string;
  active: boolean;
  options: ConvertOptions;
  enabled: boolean;
  onEnabledChange: (value: boolean) => void;
  onChange: (value: ConvertOptions) => void;
  onPreviewSeek: (time: number) => void;
}) {
  const t = useT();
  const id = useId();
  const track = useRef<HTMLDivElement>(null);
  const inHandle = useRef<HTMLButtonElement>(null),
    outHandle = useRef<HTMLButtonElement>(null);
  const drag = useRef<{
    edge: TrimEdge;
    pointer: number;
    target: HTMLElement;
  } | null>(null);
  const [dragging, setDragging] = useState<TrimEdge | null>(null);
  const error = trimError(source, options, enabled);
  const range = previewTrimRange(source, options, enabled);
  const duration = source.duration;
  const start = options.trim_start ?? 0;
  const end = options.trim_end ?? null;
  const minimumGap = Math.min(0.01, duration);
  const shownStart = Math.max(0, Math.min(start, duration - minimumGap));
  const shownEnd = Math.max(
    shownStart + minimumGap,
    Math.min(end ?? duration, duration),
  );
  const startPercent = duration > 0 ? (shownStart / duration) * 100 : 0;
  const endPercent = duration > 0 ? (shownEnd / duration) * 100 : 100;
  const gap = Math.min(0.01, duration);
  function edit(edge: TrimEdge, time: number) {
    const next = moveTrimBoundary(edge, time, shownStart, shownEnd, duration);
    if (!next) return;
    onChange({
      ...options,
      ...(edge === "start"
        ? { trim_start: next.start }
        : { trim_end: next.end }),
    });
    onPreviewSeek(trimBoundaryFrame(edge, next.start, next.end, duration));
  }
  function timeAt(clientX: number) {
    const rect = track.current?.getBoundingClientRect();
    return rect && rect.width > 0
      ? ((clientX - rect.left) / rect.width) * duration
      : 0;
  }
  function begin(
    event: PointerEvent<HTMLElement>,
    edge: TrimEdge,
    seekOnly = true,
  ) {
    if (event.button !== 0 || event.currentTarget.closest("fieldset[disabled]"))
      return;
    event.preventDefault();
    event.stopPropagation();
    (edge === "start" ? inHandle : outHandle).current?.focus();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = {
      edge,
      pointer: event.pointerId,
      target: event.currentTarget,
    };
    setDragging(edge);
    if (seekOnly)
      onPreviewSeek(trimBoundaryFrame(edge, shownStart, shownEnd, duration));
    else edit(edge, timeAt(event.clientX));
  }
  function finish() {
    const current = drag.current;
    drag.current = null;
    setDragging(null);
    if (current?.target.hasPointerCapture(current.pointer))
      current.target.releasePointerCapture(current.pointer);
  }
  function key(event: KeyboardEvent<HTMLButtonElement>, edge: TrimEdge) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const value = edge === "start" ? shownStart : shownEnd;
    let next: number;
    if (["ArrowRight", "ArrowUp"].includes(event.key))
      next = value + (event.shiftKey ? 1 : 0.1);
    else if (["ArrowLeft", "ArrowDown"].includes(event.key))
      next = value - (event.shiftKey ? 1 : 0.1);
    else if (event.key === "Home")
      next = edge === "start" ? 0 : shownStart + gap;
    else if (event.key === "End")
      next = edge === "end" ? duration : shownEnd - gap;
    else return;
    event.preventDefault();
    edit(edge, next);
  }
  const handle = (edge: TrimEdge) => (
    <button
      ref={edge === "start" ? inHandle : outHandle}
      type="button"
      role="slider"
      aria-label={t(
        edge === "start" ? "studio.trim.inPoint" : "studio.trim.outPoint",
      )}
      aria-orientation="horizontal"
      aria-valuemin={edge === "start" ? 0 : shownStart + gap}
      aria-valuemax={edge === "start" ? Math.max(0, shownEnd - gap) : duration}
      aria-valuenow={edge === "start" ? shownStart : shownEnd}
      aria-valuetext={`${(edge === "start" ? shownStart : shownEnd).toFixed(2)}s`}
      className={`absolute -inset-y-0.5 z-20 flex w-3.5 -translate-x-1/2 cursor-ew-resize touch-none items-center justify-center rounded border border-primary/50 bg-primary text-primary-foreground shadow-md outline-none transition-shadow hover:ring-2 hover:ring-primary/30 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card ${dragging === edge ? "ring-2 ring-primary/40" : ""}`}
      style={{ left: `${edge === "start" ? startPercent : endPercent}%` }}
      onPointerDown={(event) => begin(event, edge)}
      onKeyDown={(event) => key(event, edge)}
    >
      <span
        aria-hidden
        className="h-4 w-px rounded bg-current shadow-[3px_0_0_currentColor]"
      />
    </button>
  );
  return (
    <section className="space-y-3 rounded-xl border border-border/60 bg-background/30 p-3">
      <label
        className="flex cursor-pointer items-center gap-2 text-xs font-medium"
        htmlFor={id}
      >
        <Scissors className="size-3.5 text-muted-foreground" />
        {t("studio.trim.title")}
        <input
          id={id}
          className="ms-auto accent-primary"
          type="checkbox"
          checked={enabled}
          onChange={(event) => {
            const value = event.target.checked;
            onEnabledChange(value);
            onChange({
              ...options,
              trim_start: 0,
              trim_end:
                value && options.format === "gif"
                  ? Math.min(
                      duration || 30,
                      Math.max(1, Math.min(30, options.gif_seconds || 10)),
                    )
                  : null,
            });
            onPreviewSeek(0);
          }}
        />
      </label>
      {enabled && (
        <>
          {duration > 0 && (
            <div className="px-2 pt-1" dir="ltr">
              <div
                ref={track}
                className="relative h-14 touch-none select-none"
                role="group"
                aria-label={t("studio.trim.timeline")}
                onPointerDown={(event) => {
                  const time = timeAt(event.clientX);
                  begin(
                    event,
                    Math.abs(time - shownStart) <= Math.abs(time - shownEnd)
                      ? "start"
                      : "end",
                    false,
                  );
                }}
                onPointerMove={(event) => {
                  if (drag.current?.pointer === event.pointerId)
                    edit(drag.current.edge, timeAt(event.clientX));
                }}
                onPointerUp={finish}
                onPointerCancel={finish}
                onLostPointerCapture={finish}
              >
                <TrimFilmstrip
                  src={src}
                  duration={duration}
                  video={source.kind === "video"}
                  active={active}
                />
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 left-0 rounded-s-lg bg-black/65"
                  style={{ width: `${startPercent}%` }}
                />
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 right-0 rounded-e-lg bg-black/65"
                  style={{ width: `${100 - endPercent}%` }}
                />
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 border-y-2 border-primary shadow-[inset_0_0_0_1px_#ffffff15]"
                  style={{
                    left: `${startPercent}%`,
                    right: `${100 - endPercent}%`,
                  }}
                />
                {handle("start")}
                {handle("end")}
              </div>
              <div
                aria-hidden
                className="mt-2 flex justify-between font-mono text-[9px] tabular-nums text-muted-foreground/70"
              >
                <span>{audioTime(0)}</span>
                <span>{audioTime(duration / 2)}</span>
                <span>{audioTime(duration)}</span>
              </div>
            </div>
          )}
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-2">
            <label
              htmlFor={`${id}-start`}
              className="space-y-1 text-[10px] text-muted-foreground"
            >
              {t("studio.trim.inPoint")}
              <input
                id={`${id}-start`}
                type="number"
                min={0}
                max={1800}
                step="any"
                value={start}
                className={field}
                aria-label={t("studio.trim.start")}
                onFocus={() => onPreviewSeek(shownStart)}
                onChange={(event) => {
                  const value = Number(event.target.value);
                  onChange({ ...options, trim_start: value });
                  if (Number.isFinite(value))
                    onPreviewSeek(
                      Math.max(0, Math.min(value, duration || 1800)),
                    );
                }}
              />
            </label>
            <span className="mb-1.5 rounded-md bg-primary/10 px-2 py-1 text-[10px] font-medium tabular-nums text-primary">
              {range?.end != null && !error
                ? `${(range.end - range.start).toFixed(2)}s`
                : "—"}
            </span>
            <label
              htmlFor={`${id}-end`}
              className="space-y-1 text-[10px] text-muted-foreground"
            >
              {t("studio.trim.outPoint")}
              <input
                id={`${id}-end`}
                type="number"
                min={0.001}
                max={1800}
                step="any"
                value={end ?? ""}
                placeholder={t("studio.trim.fileEnd")}
                className={field}
                aria-label={t("studio.trim.end")}
                onFocus={() =>
                  onPreviewSeek(
                    trimBoundaryFrame(
                      "end",
                      shownStart,
                      shownEnd,
                      duration || shownEnd,
                    ),
                  )
                }
                onChange={(event) => {
                  const value =
                    event.target.value === ""
                      ? null
                      : Number(event.target.value);
                  onChange({ ...options, trim_end: value });
                  if (value === null || Number.isFinite(value))
                    onPreviewSeek(
                      trimBoundaryFrame(
                        "end",
                        shownStart,
                        value ?? duration,
                        duration || value || 0,
                      ),
                    );
                }}
              />
            </label>
          </div>
          {error && (
            <p role="alert" className="text-xs text-danger">
              {t(`studio.trim.error.${error}`)}
            </p>
          )}
          <details className="text-[10px] leading-relaxed text-muted-foreground">
            <summary className="cursor-pointer">
              {t("studio.trim.batchTiming")}
            </summary>
            <p className="mt-1.5">{t("studio.trim.batchHint")}</p>
          </details>
        </>
      )}
    </section>
  );
}

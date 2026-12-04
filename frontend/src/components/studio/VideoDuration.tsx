import { durationPresets, validVideoDuration } from "@/lib/videoDuration";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

export function VideoDuration({
  value,
  maximum,
  extending,
  disabled,
  onChange,
}: {
  value: number;
  maximum: number;
  extending: boolean;
  disabled?: boolean;
  onChange: (value: number) => void;
}) {
  const t = useT();
  return (
    <fieldset disabled={disabled || maximum < 1} className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <label htmlFor="video-duration" className="text-xs font-medium">
          {t(
            extending
              ? "studio.video.additionalDuration"
              : "studio.video.duration",
          )}
        </label>
        <div className="flex items-center gap-1.5">
          <input
            id="video-duration"
            type="number"
            min={1}
            max={maximum}
            step={1}
            inputMode="numeric"
            value={Number.isFinite(value) ? value : ""}
            aria-invalid={!validVideoDuration(value, maximum)}
            aria-describedby="video-duration-help"
            onChange={(event) =>
              onChange(
                event.target.value === "" ? NaN : Number(event.target.value),
              )
            }
            className="h-8 w-20 rounded-lg border border-border bg-background px-2 text-xs tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          <span className="text-xs text-muted-foreground">
            {t("studio.video.secondsUnit")}
          </span>
        </div>
      </div>
      <div className="grid grid-cols-4 gap-1">
        {durationPresets.map((seconds) => (
          <Button
            key={seconds}
            size="xs"
            variant={value === seconds ? "secondary" : "outline"}
            disabled={seconds > maximum}
            aria-pressed={value === seconds}
            onClick={() => onChange(seconds)}
          >
            {seconds}s
          </Button>
        ))}
      </div>
      <p
        id="video-duration-help"
        role={!validVideoDuration(value, maximum) ? "status" : undefined}
        className="text-[11px] text-muted-foreground"
      >
        {maximum < 1
          ? t("studio.video.durationFull")
          : t("studio.video.durationRange", { max: maximum })}
      </p>
    </fieldset>
  );
}

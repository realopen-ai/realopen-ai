import { cn } from "@/lib/utils";
import { fieldClass } from "@/components/ui/field";
import { useRef, useState, type PointerEvent } from "react";
import type { VideoAsset, VideoCrop } from "@/api/videoClient";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { useT } from "@/store/settingsStore";
const full: VideoCrop = { x: 0, y: 0, width: 1, height: 1 };
/** Normalized coordinates keep the export crop independent of display size. */
export function VideoCropEditor({
  asset,
  value,
  onChange,
  filter,
}: {
  asset: VideoAsset;
  value: VideoCrop | null;
  onChange: (value: VideoCrop | null) => void;
  filter?: string;
}) {
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    x: number;
    y: number;
    crop: VideoCrop;
    corner: boolean;
  } | null>(null);
  const [ratio, setRatio] = useState("free");
  const crop = value || full;
  function preset(next: string) {
    setRatio(next);
    if (next === "free") return;
    const parts = next.split(":").map(Number);
    const r = parts[0] / parts[1] / (asset.width / asset.height);
    const width = Math.min(1, r),
      height = Math.min(1, 1 / r);
    onChange({ x: (1 - width) / 2, y: (1 - height) / 2, width, height });
  }
  function start(e: PointerEvent<HTMLDivElement>, corner: boolean) {
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, crop, corner };
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current,
      b = root.current?.getBoundingClientRect();
    if (!d || !b) return;
    const dx = (e.clientX - d.x) / b.width,
      dy = (e.clientY - d.y) / b.height;
    if (!d.corner)
      onChange({
        ...d.crop,
        x: Math.max(0, Math.min(1 - d.crop.width, d.crop.x + dx)),
        y: Math.max(0, Math.min(1 - d.crop.height, d.crop.y + dy)),
      });
    else {
      const width = Math.max(0.05, Math.min(1 - d.crop.x, d.crop.width + dx));
      let height = Math.max(0.05, Math.min(1 - d.crop.y, d.crop.height + dy));
      let w = width;
      if (ratio !== "free") {
        const [a, z] = ratio.split(":").map(Number);
        const r = a / z / (asset.width / asset.height);
        height = Math.min(1 - d.crop.y, width / r);
        w = Math.min(width, height * r);
      }
      onChange({ ...d.crop, width: w, height });
    }
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <label className="text-xs">{t("studio.video.crop")}</label>
        <Select
          size="sm"
          className="w-auto min-w-24"
          aria-label={t("studio.video.cropRatio")}
          value={ratio}
          onValueChange={preset}
          options={["free", "16:9", "9:16", "1:1", "4:3"].map((value) => ({
            value,
            label: value === "free" ? t("studio.video.free") : value,
          }))}
        />
        <Button
          size="xs"
          variant="ghost"
          onClick={() => {
            onChange(null);
            setRatio("free");
          }}
        >
          {t("studio.video.reset")}
        </Button>
      </div>
      <div
        ref={root}
        className="relative mx-auto max-h-[50vh] w-full overflow-hidden rounded-xl bg-black"
        style={{ aspectRatio: `${asset.width}/${asset.height}` }}
      >
        <img
          src={asset.thumbnail_url}
          alt=""
          className="h-full w-full object-fill"
          style={{ filter }}
          draggable={false}
        />
        <div
          className="absolute touch-none cursor-move border-2 border-white bg-transparent shadow-[0_0_0_999px_#0008]"
          style={{
            left: `${crop.x * 100}%`,
            top: `${crop.y * 100}%`,
            width: `${crop.width * 100}%`,
            height: `${crop.height * 100}%`,
          }}
          onPointerDown={(e) => start(e, false)}
          onPointerMove={move}
          onPointerUp={() => {
            drag.current = null;
          }}
          onPointerCancel={() => {
            drag.current = null;
          }}
        >
          <div className="pointer-events-none absolute inset-0 grid grid-cols-3 grid-rows-3">
            {Array.from({ length: 9 }, (_, i) => (
              <span key={i} className="border border-white/20" />
            ))}
          </div>
          <div
            className="absolute -bottom-2 -right-2 size-5 touch-none cursor-nwse-resize rounded-sm border-2 border-white bg-black"
            onPointerDown={(e) => start(e, true)}
            onPointerMove={move}
            onPointerUp={() => {
              drag.current = null;
            }}
          />
        </div>
      </div>
      <div className="grid grid-cols-4 gap-2">
        {(["x", "y", "width", "height"] as const).map((key) => (
          <label key={key} className="text-[11px] text-muted-foreground">
            {t(`studio.video.crop.${key}`)} %
            <input
              type="number"
              min={key === "x" || key === "y" ? 0 : 5}
              max={100}
              step={1}
              className={cn(fieldClass, "mt-1 h-8 w-full px-2")}
              value={Math.round(crop[key] * 100)}
              onChange={(e) => {
                const next = { ...crop, [key]: Number(e.target.value) / 100 };
                if (
                  next.width > 0 &&
                  next.height > 0 &&
                  next.x + next.width <= 1 &&
                  next.y + next.height <= 1
                )
                  onChange(next);
              }}
            />
          </label>
        ))}
      </div>
    </div>
  );
}

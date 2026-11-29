import { useEffect, useRef, useState, type PointerEvent } from "react";
import { expandMaskPixels } from "@/lib/imageMask";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

interface Props {
  image: string;
  width: number;
  height: number;
  value: string | null;
  disabled: boolean;
  onChange: (mask: string | null) => void;
}

function drawWorkingCrop(
  context: CanvasRenderingContext2D,
  picture: HTMLImageElement,
  width: number,
  height: number,
) {
  const scale = Math.max(
    width / picture.naturalWidth,
    height / picture.naturalHeight,
  );
  const sw = width / scale,
    sh = height / scale;
  context.drawImage(
    picture,
    (picture.naturalWidth - sw) / 2,
    (picture.naturalHeight - sh) / 2,
    sw,
    sh,
    0,
    0,
    width,
    height,
  );
}

/** The overlay is pink; the exported mask is opaque white edits on black. */
export function MaskEditor({
  image,
  width,
  height,
  value,
  disabled,
  onChange,
}: Props) {
  const t = useT();
  const canvas = useRef<HTMLCanvasElement>(null);
  const mask = useRef<HTMLCanvasElement | null>(null);
  const last = useRef<{ x: number; y: number } | null>(null);
  const emitted = useRef<string | null>(null);
  const alive = useRef(true);
  const loadVersion = useRef(0);
  const [loadingMask, setLoadingMask] = useState(false);
  const history = useRef<string[]>([]);
  const [eraser, setEraser] = useState(false);
  const [brush, setBrush] = useState(6);
  const [preview, setPreview] = useState("");
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const [undoCount, setUndoCount] = useState(0);
  const [dimensions, setDimensions] = useState({ width: 1, height: 1 });

  function display() {
    const overlay = canvas.current;
    const source = mask.current;
    if (!overlay || !source) return;
    const context = overlay.getContext("2d")!;
    context.clearRect(0, 0, overlay.width, overlay.height);
    context.drawImage(source, 0, 0);
    const pixels = context.getImageData(0, 0, overlay.width, overlay.height);
    for (let i = 0; i < pixels.data.length; i += 4) {
      const alpha = pixels.data[i] >= 128 ? Math.round(255 * 0.45) : 0;
      pixels.data[i] = 236;
      pixels.data[i + 1] = 72;
      pixels.data[i + 2] = 153;
      pixels.data[i + 3] = alpha;
    }
    context.putImageData(pixels, 0, 0);
  }

  useEffect(() => {
    let cancelled = false;
    alive.current = true;
    setReady(false);
    setError(false);
    last.current = null;
    emitted.current = null;
    history.current = [];
    setUndoCount(0);
    const picture = new Image();
    picture.onload = () => {
      if (cancelled || !canvas.current) return;
      if (
        picture.naturalWidth * picture.naturalHeight > 16_000_000 ||
        Math.max(picture.naturalWidth, picture.naturalHeight) > 8192
      ) {
        setError(true);
        return;
      }
      const internal = document.createElement("canvas");
      if (
        !Number.isInteger(width) ||
        !Number.isInteger(height) ||
        width < 1 ||
        height < 1 ||
        width * height > 1024 * 1024
      ) {
        setError(true);
        return;
      }
      internal.width = canvas.current.width = width;
      internal.height = canvas.current.height = height;
      // The working canvas matches the centered inference crop, including white
      // alpha compositing. Keep all editing and undo buffers at generation size.
      const working = document.createElement("canvas");
      working.width = width;
      working.height = height;
      const ctx = working.getContext("2d")!;
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, width, height);
      drawWorkingCrop(ctx, picture, width, height);
      setPreview(working.toDataURL("image/png"));
      internal
        .getContext("2d")!
        .fillRect(0, 0, internal.width, internal.height);
      mask.current = internal;
      setDimensions({ width: internal.width, height: internal.height });
      setReady(true);
    };
    picture.onerror = () => {
      if (!cancelled) setError(true);
    };
    picture.src = image;
    return () => {
      cancelled = true;
      alive.current = false;
      loadVersion.current++;
    };
  }, [image, width, height]);

  useEffect(() => {
    if (!ready || value === emitted.current) {
      setLoadingMask(false);
      return;
    }
    let cancelled = false;
    const version = ++loadVersion.current;
    setLoadingMask(!!value);
    if (!value) {
      const internal = mask.current;
      internal
        ?.getContext("2d")
        ?.clearRect(0, 0, internal.width, internal.height);
      if (internal) {
        internal.getContext("2d")!.fillStyle = "black";
        internal
          .getContext("2d")!
          .fillRect(0, 0, internal.width, internal.height);
      }
      display();
      return;
    }
    const picture = new Image();
    picture.onload = () => {
      if (cancelled || version !== loadVersion.current || !mask.current) return;
      const context = mask.current.getContext("2d")!;
      context.imageSmoothingEnabled = false;
      drawWorkingCrop(
        context,
        picture,
        mask.current.width,
        mask.current.height,
      );
      setLoadingMask(false);
      display();
    };
    picture.onerror = () => {
      if (!cancelled) {
        setError(true);
        setLoadingMask(false);
      }
    };
    picture.src = value;
    return () => {
      cancelled = true;
    };
  }, [value, ready]);

  function publish() {
    const source = mask.current;
    if (!source) return;
    const pixels = source
      .getContext("2d")!
      .getImageData(0, 0, source.width, source.height).data;
    let painted = false;
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i] >= 128) {
        painted = true;
        break;
      }
    }
    const data = painted ? source.toDataURL("image/png") : null;
    emitted.current = data;
    onChange(data);
  }

  function stroke(event: PointerEvent<HTMLCanvasElement>, begin: boolean) {
    if (
      !ready ||
      loadingMask ||
      disabled ||
      error ||
      !event.isPrimary ||
      (begin && event.button !== 0) ||
      !mask.current ||
      !canvas.current
    )
      return;
    const bounds = canvas.current.getBoundingClientRect();
    const point = {
      x: ((event.clientX - bounds.left) * mask.current.width) / bounds.width,
      y: ((event.clientY - bounds.top) * mask.current.height) / bounds.height,
    };
    if (begin) {
      history.current = [
        ...history.current.slice(-9),
        mask.current.toDataURL("image/png"),
      ];
      setUndoCount(history.current.length);
      last.current = point;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    if (!last.current) return;
    for (const [context, color, operation] of [
      [
        mask.current.getContext("2d")!,
        eraser ? "black" : "white",
        "source-over",
      ],
      [
        canvas.current.getContext("2d")!,
        eraser ? "rgba(236,72,153,1)" : "rgba(236,72,153,0.45)",
        eraser ? "destination-out" : "source-over",
      ],
    ] as const) {
      context.globalCompositeOperation = operation;
      context.strokeStyle = color;
      context.fillStyle = color;
      context.lineWidth =
        (Math.min(mask.current.width, mask.current.height) * brush) / 100;
      context.lineCap = "round";
      context.lineJoin = "round";
      context.beginPath();
      context.moveTo(last.current.x, last.current.y);
      context.lineTo(point.x + 0.01, point.y + 0.01);
      context.stroke();
      context.globalCompositeOperation = "source-over";
    }
    last.current = point;
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">
        {t("images.maskHelp")} {t("images.expandMaskHelp")}
      </p>
      <div className="flex flex-wrap gap-1">
        <Button
          type="button"
          size="sm"
          variant={!eraser ? "secondary" : "ghost"}
          aria-pressed={!eraser}
          disabled={disabled || !ready || loadingMask || error}
          onClick={() => setEraser(false)}
        >
          {t("images.paintMask")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant={eraser ? "secondary" : "ghost"}
          aria-pressed={eraser}
          disabled={disabled || !ready || loadingMask || error}
          onClick={() => setEraser(true)}
        >
          {t("images.eraseMask")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={disabled || !undoCount || error}
          onClick={() => {
            const snapshot = history.current.pop();
            setUndoCount(history.current.length);
            if (!snapshot) return;
            const version = ++loadVersion.current;
            const picture = new Image();
            picture.onload = () => {
              if (
                alive.current &&
                version === loadVersion.current &&
                mask.current
              ) {
                mask.current.getContext("2d")!.drawImage(picture, 0, 0);
                display();
                publish();
              }
            };
            picture.src = snapshot;
          }}
        >
          {t("images.undoMask")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={disabled || !ready || loadingMask || error || !value}
          onClick={() => {
            const internal = mask.current;
            if (!internal) return;
            history.current = [
              ...history.current.slice(-9),
              internal.toDataURL("image/png"),
            ];
            setUndoCount(history.current.length);
            const context = internal.getContext("2d")!;
            const data = context.getImageData(
              0,
              0,
              internal.width,
              internal.height,
            );
            data.data.set(
              expandMaskPixels(
                data.data,
                internal.width,
                internal.height,
                Math.max(
                  1,
                  Math.round(Math.min(internal.width, internal.height) / 32),
                ),
              ),
            );
            context.putImageData(data, 0, 0);
            display();
            publish();
          }}
        >
          {t("images.expandMask")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={disabled || !ready}
          onClick={() => {
            if (mask.current) {
              const context = mask.current.getContext("2d")!;
              context.fillStyle = "black";
              context.fillRect(0, 0, mask.current.width, mask.current.height);
              display();
            }
            history.current = [];
            setUndoCount(0);
            emitted.current = null;
            onChange(null);
          }}
        >
          {t("images.clearMask")}
        </Button>
      </div>
      <label className="flex items-center gap-2 text-xs">
        <span>{t("images.brushSize")}</span>
        <input
          type="range"
          min="1"
          max="20"
          value={brush}
          disabled={disabled}
          onChange={(event) => setBrush(Number(event.target.value))}
          className="min-w-0 flex-1 accent-primary"
        />
      </label>
      <p className="text-xs text-muted-foreground">
        {t("images.workingCrop", { width, height })}
      </p>
      <div
        className="relative overflow-hidden rounded-lg bg-white"
        style={{ aspectRatio: `${dimensions.width}/${dimensions.height}` }}
      >
        <img
          src={preview}
          alt={t("images.sourceImage")}
          draggable={false}
          className="absolute inset-0 h-full w-full"
        />
        <canvas
          ref={canvas}
          aria-label={t("images.maskCanvas")}
          className="absolute inset-0 h-full w-full touch-none cursor-crosshair"
          onPointerDown={(event) => stroke(event, true)}
          onPointerMove={(event) => {
            if (last.current) stroke(event, false);
          }}
          onPointerUp={(event) => {
            if (!last.current) return;
            last.current = null;
            event.currentTarget.releasePointerCapture(event.pointerId);
            display();
            publish();
          }}
          onPointerCancel={() => {
            if (last.current) {
              last.current = null;
              display();
              publish();
            }
          }}
        />
      </div>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {t("images.maskLoadFailed")}
        </p>
      )}
    </div>
  );
}

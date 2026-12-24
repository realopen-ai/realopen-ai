import { useEffect, useRef } from "react";
import { ArrowLeft, ArrowRight, Trash2 } from "lucide-react";
import type { ImageReference, ImageGeneration } from "@/api/imagesClient";
import { useT } from "@/store/settingsStore";
import { Button } from "@/components/ui/button";

export function referenceUrl(ref: ImageReference) {
  return ref.image
    ? `data:image/png;base64,${ref.image}`
    : `/api/images/generations/${encodeURIComponent(ref.generation_id || "")}/image?variant=${ref.reference_index ? `reference-${ref.reference_index}` : "original"}`;
}
export function ReferenceImages({
  value,
  onChange,
  disabled,
  reading,
  onReading,
  onError,
  history,
}: {
  value: ImageReference[];
  onChange: (value: ImageReference[]) => void;
  disabled: boolean;
  reading: boolean;
  onReading: (value: boolean) => void;
  onError: (message: string) => void;
  history: ImageGeneration[];
}) {
  const t = useT();
  const version = useRef(0);
  const reader = useRef<FileReader | null>(null);
  useEffect(
    () => () => {
      version.current++;
      reader.current?.abort();
    },
    [],
  );
  const blocked = disabled || reading;
  return (
    <div className="mt-3 space-y-3 border-t border-border/60 pt-3">
      <p className="text-xs leading-relaxed text-muted-foreground">
        {t("images.referencesHelp")}
      </p>
      <div className="grid grid-cols-3 gap-2">
        {value.map((ref, i) => (
          <div
            key={i}
            className="min-w-0 rounded-lg border border-border bg-background/60 p-1.5"
          >
            <div className="mb-1 text-xs font-medium">
              {t("images.referenceNumber").replace("{number}", String(i + 1))}
            </div>
            <img
              src={referenceUrl(ref)}
              alt={t("images.referenceNumber").replace(
                "{number}",
                String(i + 1),
              )}
              className="aspect-square w-full rounded bg-white object-contain"
              onError={(event) => {
                event.currentTarget.style.opacity = "0.3";
              }}
            />
            <div className="mt-1 flex justify-between">
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-6"
                aria-label={t("images.moveEarlier")}
                disabled={blocked || i === 0}
                onClick={() => {
                  const next = [...value];
                  [next[i - 1], next[i]] = [next[i], next[i - 1]];
                  onChange(next);
                }}
              >
                <ArrowLeft className="rtl:rotate-180 size-3" />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-6"
                aria-label={t("images.removeReference")}
                disabled={blocked}
                onClick={() => onChange(value.filter((_, n) => n !== i))}
              >
                <Trash2 className="size-3" />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-6"
                aria-label={t("images.moveLater")}
                disabled={blocked || i === value.length - 1}
                onClick={() => {
                  const next = [...value];
                  [next[i + 1], next[i]] = [next[i], next[i + 1]];
                  onChange(next);
                }}
              >
                <ArrowRight className="rtl:rotate-180 size-3" />
              </Button>
            </div>
          </div>
        ))}
      </div>
      {value.length < 3 && (
        <>
          <label className="block text-xs font-medium">
            {t("images.addReferences")}
            <input
              type="file"
              multiple
              accept="image/png,image/jpeg,image/webp"
              disabled={blocked}
              className="mt-2 block w-full text-xs file:me-2 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-foreground"
              onChange={async (event) => {
                const files = Array.from(event.currentTarget.files || []);
                event.currentTarget.value = "";
                if (!files.length) return;
                if (files.length + value.length > 3) {
                  onError(t("images.referencesLimit"));
                  return;
                }
                if (
                  files.some(
                    (file) =>
                      !["image/png", "image/jpeg", "image/webp"].includes(
                        file.type,
                      ) || file.size > 10 * 1024 * 1024,
                  )
                ) {
                  onError(t("images.referenceFileLimit"));
                  return;
                }
                const current = ++version.current;
                onReading(true);
                try {
                  const refs: ImageReference[] = [];
                  for (const file of files) {
                    const data = await new Promise<string>(
                      (resolve, reject) => {
                        const fr = new FileReader();
                        reader.current = fr;
                        fr.onload = () =>
                          resolve(String(fr.result).split(",")[1]);
                        fr.onerror = () =>
                          reject(new Error(t("images.sourceFailed")));
                        fr.onabort = () => reject(new Error("aborted"));
                        fr.readAsDataURL(file);
                      },
                    );
                    refs.push({ image: data });
                  }
                  if (current === version.current)
                    onChange([...value, ...refs]);
                } catch (error) {
                  if (current === version.current)
                    onError(
                      error instanceof Error
                        ? error.message
                        : t("images.sourceFailed"),
                    );
                } finally {
                  if (current === version.current) onReading(false);
                }
              }}
            />
          </label>
          {history.length > 0 && (
            <select
              aria-label={t("images.referenceFromHistory")}
              disabled={blocked}
              className="w-full rounded-lg border border-border bg-background p-2 text-xs"
              value=""
              onChange={(e) => {
                if (e.target.value)
                  onChange([...value, { generation_id: e.target.value }]);
              }}
            >
              <option value="">{t("images.referenceFromHistory")}</option>
              {history.map((row) => (
                <option value={row.id} key={row.id}>
                  {row.prompt.slice(0, 70)}
                </option>
              ))}
            </select>
          )}
        </>
      )}
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {t("images.referencesExample")}
      </p>
      <p className="text-[11px] text-muted-foreground">
        {t("images.referencesOrder")}
      </p>
    </div>
  );
}

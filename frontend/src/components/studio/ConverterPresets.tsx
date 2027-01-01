import { cn } from "@/lib/utils";
import { fieldClass } from "@/components/ui/field";
import { useEffect, useState } from "react";
import { BookmarkPlus, Trash2 } from "lucide-react";
import type { ConvertOptions, OutputFormat } from "@/api/converterClient";
import { Button } from "@/components/ui/button";
import {
  loadPresets,
  matchesPreset,
  PRESET_NAME_LIMIT,
  sharePresets,
  storePresets,
  withPreset,
  type ConverterPreset,
  type PresetOptions,
} from "@/lib/converterPresets";
import { Select } from "@/components/ui/select";
import { useT } from "@/store/settingsStore";

const field = cn(fieldClass, "min-w-0 flex-1 py-2");

/** Named conversion settings, the same in every browser. */
export function ConverterPresets({
  options,
  formats,
  canSave,
  onApply,
}: {
  options: ConvertOptions;
  /** Formats the selected file can be converted to. */
  formats: OutputFormat[];
  canSave: boolean;
  onApply: (options: PresetOptions) => void;
}) {
  const t = useT();
  const [presets, setPresets] = useState(loadPresets);
  const [chosen, setChosen] = useState("");
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [failed, setFailed] = useState(false);
  const current = presets.find(
    (item) => item.name === chosen && matchesPreset(item, options),
  );

  useEffect(() => {
    let live = true;
    sharePresets()
      .then((all) => live && setPresets(all))
      .catch(() => {}); // those of this browser still work
    return () => {
      live = false;
    };
  }, []);

  function keep(change: (presets: ConverterPreset[]) => ConverterPreset[]) {
    // Another tab may have changed the list in the meantime.
    const next = change(loadPresets());
    setPresets(next);
    const stored = storePresets(next);
    setFailed(false);
    sharePresets(change)
      .then(setPresets)
      .catch(() => setFailed(!stored));
    return next;
  }
  function save() {
    if (!name.trim() || !canSave) return;
    const next = keep((presets) => withPreset(presets, name, options));
    setChosen(next[0].name);
    setNaming(false);
    setName("");
  }

  return (
    <div className="space-y-2 text-xs">
      {presets.length > 0 && (
        <div className="flex items-center gap-2">
          <Select
            aria-label={t("studio.convert.presets")}
            className="w-auto flex-1"
            value={current?.name ?? ""}
            onValueChange={(name) => {
              const preset = presets.find((item) => item.name === name);
              setChosen(preset?.name ?? "");
              if (preset) onApply(preset.options);
            }}
            options={[
              { value: "", label: t("studio.convert.presets.choose") },
              ...presets.map((item) => ({
                value: item.name,
                label: `${item.name} · ${item.options.format.toUpperCase()}`,
                disabled: !formats.includes(item.options.format),
              })),
            ]}
          />
          {current && (
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              aria-label={t("studio.convert.presets.delete")}
              title={t("studio.convert.presets.delete")}
              onClick={() => {
                keep((presets) =>
                  presets.filter((item) => item.name !== current.name),
                );
                setChosen("");
              }}
            >
              <Trash2 />
            </Button>
          )}
        </div>
      )}
      {naming ? (
        <div className="flex items-center gap-2">
          <input
            autoFocus
            aria-label={t("studio.convert.presets.name")}
            placeholder={t("studio.convert.presets.name")}
            className={field}
            maxLength={PRESET_NAME_LIMIT}
            value={name}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                // The surrounding form would start the conversion.
                event.preventDefault();
                save();
              } else if (event.key === "Escape") setNaming(false);
            }}
          />
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={!name.trim() || !canSave}
            onClick={save}
          >
            {t("studio.convert.presets.confirm")}
          </Button>
        </div>
      ) : (
        <Button
          type="button"
          size="xs"
          variant="ghost"
          disabled={!canSave}
          onClick={() => setNaming(true)}
        >
          <BookmarkPlus />
          {t("studio.convert.presets.save")}
        </Button>
      )}
      {failed && (
        <p role="alert" className="text-danger">
          {t("studio.convert.presets.error")}
        </p>
      )}
    </div>
  );
}

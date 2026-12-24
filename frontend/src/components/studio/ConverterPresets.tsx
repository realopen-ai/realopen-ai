import { useState } from "react";
import { BookmarkPlus, Trash2 } from "lucide-react";
import type { ConvertOptions, OutputFormat } from "@/api/converterClient";
import { Button } from "@/components/ui/button";
import {
  loadPresets,
  matchesPreset,
  PRESET_NAME_LIMIT,
  storePresets,
  withPreset,
  type ConverterPreset,
  type PresetOptions,
} from "@/lib/converterPresets";
import { useT } from "@/store/settingsStore";

const field =
  "min-w-0 flex-1 rounded-lg border border-border/70 bg-background/70 px-3 py-2 text-xs font-normal outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** Named conversion settings, kept in this browser. */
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

  function keep(next: ConverterPreset[]) {
    setPresets(next);
    setFailed(!storePresets(next));
  }
  function save() {
    if (!name.trim() || !canSave) return;
    // Another tab may have changed the list in the meantime.
    const next = withPreset(loadPresets(), name, options);
    keep(next);
    setChosen(next[0].name);
    setNaming(false);
    setName("");
  }

  return (
    <div className="space-y-2 text-xs">
      {presets.length > 0 && (
        <div className="flex items-center gap-2">
          <select
            aria-label={t("studio.convert.presets")}
            className={field}
            value={current?.name ?? ""}
            onChange={(event) => {
              const preset = presets.find(
                (item) => item.name === event.target.value,
              );
              setChosen(preset?.name ?? "");
              if (preset) onApply(preset.options);
            }}
          >
            <option value="">{t("studio.convert.presets.choose")}</option>
            {presets.map((item) => (
              <option
                key={item.name}
                value={item.name}
                disabled={!formats.includes(item.options.format)}
              >
                {item.name} · {item.options.format.toUpperCase()}
              </option>
            ))}
          </select>
          {current && (
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              aria-label={t("studio.convert.presets.delete")}
              title={t("studio.convert.presets.delete")}
              onClick={() => {
                keep(
                  loadPresets().filter((item) => item.name !== current.name),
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

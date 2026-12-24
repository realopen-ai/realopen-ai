import {
  outputFormats,
  TARGET_MAX_MB,
  TARGET_MIN_MB,
  type ConvertOptions,
} from "../api/converterClient.ts";

/** Everything except the trimmed segment, which belongs to one file. */
export type PresetOptions = Omit<ConvertOptions, "trim_start" | "trim_end">;
export interface ConverterPreset {
  name: string;
  options: PresetOptions;
}
export const PRESET_LIMIT = 20;
export const PRESET_NAME_LIMIT = 40;
const KEY = "studio-converter-presets";
const between = (value: unknown, min: number, max: number) =>
  typeof value === "number" && value >= min && value <= max;

function valid(value: unknown): value is ConverterPreset {
  const preset = value as ConverterPreset | null;
  const options = preset?.options;
  return (
    !!options &&
    typeof preset.name === "string" &&
    !!preset.name.trim() &&
    preset.name.length <= PRESET_NAME_LIMIT &&
    outputFormats.includes(options.format) &&
    ["small", "balanced", "high"].includes(options.quality) &&
    [0, 640, 1280, 1920, 2560, 3840].includes(options.max_edge) &&
    [128, 192, 320].includes(options.bitrate) &&
    [8, 12, 24].includes(options.fps) &&
    [72, 150, 300].includes(options.dpi ?? 150) &&
    Number.isInteger(options.gif_seconds) &&
    between(options.gif_seconds, 1, 30) &&
    [0, 1, 2, 5, 10, 30, 60].includes(options.frame_every ?? 0) &&
    (options.target_mb == null ||
      between(options.target_mb, TARGET_MIN_MB, TARGET_MAX_MB))
  );
}

export function loadPresets(): ConverterPreset[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(value)
      ? value.filter(valid).slice(0, PRESET_LIMIT)
      : [];
  } catch {
    return [];
  }
}

/** Returns false when the browser cannot keep the presets. */
export function storePresets(presets: ConverterPreset[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(presets));
    return true;
  } catch {
    return false;
  }
}

/** False once a setting has been changed since the preset was applied. */
export const matchesPreset = (
  preset: ConverterPreset,
  options: ConvertOptions,
) =>
  Object.entries(preset.options).every(
    ([key, value]) =>
      (options[key as keyof PresetOptions] ?? null) === (value ?? null),
  );

/** Add a preset, or replace the one with the same name. */
export function withPreset(
  presets: ConverterPreset[],
  name: string,
  { trim_start: _start, trim_end: _end, ...options }: ConvertOptions,
): ConverterPreset[] {
  const clean = name.trim().slice(0, PRESET_NAME_LIMIT);
  if (!clean) return presets;
  const rest = presets.filter(
    (item) => item.name.toLowerCase() !== clean.toLowerCase(),
  );
  return [{ name: clean, options }, ...rest].slice(0, PRESET_LIMIT);
}

import { useSettingsStore } from "@/store/settingsStore";

/** The app language, in the browser's regional variant when it has one. */
function locale(): string {
  const { language } = useSettingsStore.getState();
  const regional = (
    typeof navigator === "undefined" ? [] : (navigator.languages ?? [])
  ).find((tag) => tag.toLowerCase().split("-")[0] === language);
  try {
    // The app writes counts with these digits in every language.
    return new Intl.Locale(regional ?? language, {
      numberingSystem: "latn",
    }).toString();
  } catch {
    return language;
  }
}

type DateValue = string | number | Date;

const DAY = { year: "numeric", month: "short", day: "numeric" } as const;
const TIME = { hour: "numeric", minute: "2-digit" } as const;

function format(value: DateValue, options: Intl.DateTimeFormatOptions): string {
  const date = new Date(value);
  // An empty value is stored as 0.
  if (!value || Number.isNaN(date.getTime())) return "—";
  try {
    return new Intl.DateTimeFormat(locale(), options).format(date);
  } catch (error) {
    // A time zone that this browser does not know.
    if (!(error instanceof RangeError) || !options.timeZone) throw error;
    return format(value, { ...options, timeZone: undefined });
  }
}

export function formatDate(value: DateValue): string {
  return format(value, DAY);
}

export function formatDateTime(value: DateValue, timeZone?: string): string {
  return format(value, { ...DAY, ...TIME, timeZone });
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat(locale()).format(value);
}

const UNITS = ["byte", "kilobyte", "megabyte", "gigabyte"] as const;

/** A file size, such as "1.2 MB", "1,2 Mo" or "1.2 م.ب". */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "—";
  let size = bytes;
  let unit = 0;
  while (size >= 1024 && unit < UNITS.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return new Intl.NumberFormat(locale(), {
    style: "unit",
    unit: UNITS[unit],
    unitDisplay: unit ? "short" : "narrow",
    maximumFractionDigits: unit ? 1 : 0,
  })
    .format(size)
    .replace("kB", "KB")
    .replace(/(\d)B$/, "$1 B");
}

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

const CALENDAR = {
  short: { ...DAY, weekday: "short" },
  full: { ...DAY, month: "long", weekday: "long" },
  month: { year: "numeric", month: "long" },
  weekday: { weekday: "short" },
  hour: { hour: "numeric" },
} as const;

/** A plain day ("2026-12-25") or hour ("2026-12-25T09") of the calendar. */
export function formatCalendar(
  value: string,
  style: keyof typeof CALENDAR,
): string {
  const [day, hour = "00"] = value.split("T");
  return format(`${day}T${hour}:00:00Z`, {
    ...CALENDAR[style],
    timeZone: "UTC",
  });
}

/** How long ago something happened, such as "5 minutes ago". */
export function formatRelative(value: DateValue): string {
  const time = new Date(value).getTime();
  if (!value || Number.isNaN(time)) return "—";
  const minutes = Math.max(0, Math.floor((Date.now() - time) / 60_000));
  const relative = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
  if (minutes < 1) return relative.format(0, "second");
  if (minutes < 60) return relative.format(-minutes, "minute");
  if (minutes < 1440) return relative.format(-Math.floor(minutes / 60), "hour");
  return relative.format(-Math.floor(minutes / 1440), "day");
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat(locale()).format(value);
}

const UNITS = ["byte", "kilobyte", "megabyte", "gigabyte"] as const;

/** A file size, such as "1.2 MB", "1,2 Mo" or "1.2 م.ب". */
export function formatBytes(
  bytes: number | null | undefined,
  step = 1024,
): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "—";
  let size = bytes;
  let unit = 0;
  while (size >= step && unit < UNITS.length - 1) {
    size /= step;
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
    .replace(/(\d)([Bo])$/, "$1 $2");
}

/** A model size, counted in thousands as on Ollama and Hugging Face. */
export const modelBytes = (size: number | null | undefined) =>
  formatBytes(size, 1000);

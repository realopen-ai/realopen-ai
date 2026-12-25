/** Calendar days as "2026-12-25", free of time zones. */

const toUtc = (day: string) => new Date(`${day}T00:00:00Z`);
const toDay = (date: Date) => date.toISOString().slice(0, 10);

export function addDays(day: string, count: number): string {
  const date = toUtc(day);
  date.setUTCDate(date.getUTCDate() + count);
  return toDay(date);
}

/** The same day in another month, or that month's last day if it is shorter. */
export function addMonths(day: string, count: number): string {
  const date = toUtc(day);
  const wanted = date.getUTCDate();
  date.setUTCDate(1);
  date.setUTCMonth(date.getUTCMonth() + count);
  const last = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0),
  ).getUTCDate();
  date.setUTCDate(Math.min(wanted, last));
  return toDay(date);
}

/** How many days the week has already run. `firstDay`: 1 is Monday, 7 Sunday. */
export function dayOfWeek(day: string, firstDay: number): number {
  return (toUtc(day).getUTCDay() - firstDay + 7) % 7;
}

/** Six weeks around the month of `day`, so that every month is as tall. */
export function monthWeeks(day: string, firstDay: number): string[][] {
  const first = `${day.slice(0, 8)}01`;
  const start = addDays(first, -dayOfWeek(first, firstDay));
  return Array.from({ length: 6 }, (_, week) =>
    Array.from({ length: 7 }, (_, index) => addDays(start, week * 7 + index)),
  );
}

/** The first day of the week where the user lives. Monday when unknown. */
export function firstWeekday(language: string): number {
  try {
    const locale = new Intl.Locale(language) as Intl.Locale & {
      getWeekInfo?: () => { firstDay: number };
      weekInfo?: { firstDay: number };
    };
    return (locale.getWeekInfo?.() ?? locale.weekInfo)?.firstDay ?? 1;
  } catch {
    return 1;
  }
}

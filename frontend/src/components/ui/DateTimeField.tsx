import { useRef, useState, type KeyboardEvent } from "react";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { fieldClass } from "@/components/ui/field";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Select } from "@/components/ui/select";
import {
  addDays,
  addMonths,
  dayOfWeek,
  firstWeekday,
  monthWeeks,
} from "@/lib/calendar";
import { formatCalendar } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useDirection, useT } from "@/store/settingsStore";

const pad = (value: number) => String(value).padStart(2, "0");
const today = () => {
  const now = new Date();
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
};

/** The app's own date and time control. `value` is "2026-12-25T09:00". */
export function DateTimeField({
  value,
  onChange,
  disabled,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  label: string;
}) {
  const t = useT();
  const rtl = useDirection() === "rtl";
  const [open, setOpen] = useState(false);
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/.exec(value);
  const day = match?.[1] ?? today();
  const hour = Number(match?.[2] ?? 9);
  const minute = Number(match?.[3] ?? 0);
  // The day that the arrow keys are on; its month is the one shown.
  const [cursor, setCursor] = useState(day);
  const grid = useRef<HTMLDivElement>(null);
  const firstDay = firstWeekday(navigator.language);
  const weeks = monthWeeks(cursor, firstDay);
  const change = (next: { day?: string; hour?: number; minute?: number }) =>
    onChange(
      `${next.day ?? day}T${pad(next.hour ?? hour)}:${pad(next.minute ?? minute)}`,
    );
  const focusDay = (next: string) => {
    setCursor(next);
    requestAnimationFrame(() =>
      grid.current?.querySelector<HTMLElement>(`[data-day="${next}"]`)?.focus(),
    );
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const column = dayOfWeek(cursor, firstDay);
    const next = {
      ArrowLeft: () => addDays(cursor, rtl ? 1 : -1),
      ArrowRight: () => addDays(cursor, rtl ? -1 : 1),
      ArrowUp: () => addDays(cursor, -7),
      ArrowDown: () => addDays(cursor, 7),
      Home: () => addDays(cursor, -column),
      End: () => addDays(cursor, 6 - column),
      PageUp: () => addMonths(cursor, event.shiftKey ? -12 : -1),
      PageDown: () => addMonths(cursor, event.shiftKey ? 12 : 1),
    }[event.key];
    if (!next) return;
    event.preventDefault();
    focusDay(next());
  };

  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      <Popover
        open={open}
        onOpenChange={(next) => {
          if (next) setCursor(day);
          setOpen(next);
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            disabled={disabled}
            aria-label={`${t("dateTime.date")}: ${formatCalendar(day, "full")}`}
            className={cn(
              fieldClass,
              "flex h-9 min-w-40 flex-1 items-center justify-between max-sm:basis-full gap-2 text-start hover:bg-surface-hover",
            )}
          >
            <span className="truncate">{formatCalendar(day, "short")}</span>
            <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          className="w-72 p-3"
          aria-label={t("dateTime.date")}
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            focusDay(day);
          }}
        >
          <div className="mb-2 flex items-center justify-between">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("dateTime.previousMonth")}
              onClick={() => setCursor(addMonths(cursor, -1))}
            >
              <ChevronLeft className="rtl:rotate-180" />
            </Button>
            <span className="text-[13.5px] font-medium" aria-live="polite">
              {formatCalendar(cursor, "month")}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("dateTime.nextMonth")}
              onClick={() => setCursor(addMonths(cursor, 1))}
            >
              <ChevronRight className="rtl:rotate-180" />
            </Button>
          </div>
          <div
            ref={grid}
            role="grid"
            aria-label={formatCalendar(cursor, "month")}
            onKeyDown={onKeyDown}
          >
            <div role="row" className="grid grid-cols-7">
              {weeks[0]!.map((date) => (
                <span
                  key={date}
                  role="columnheader"
                  className="flex h-7 items-center justify-center text-[11px] text-muted-foreground"
                >
                  {formatCalendar(date, "weekday")}
                </span>
              ))}
            </div>
            {weeks.map((week) => (
              <div key={week[0]} role="row" className="grid grid-cols-7">
                {week.map((date) => (
                  <button
                    key={date}
                    type="button"
                    role="gridcell"
                    data-day={date}
                    tabIndex={date === cursor ? 0 : -1}
                    aria-selected={date === day}
                    aria-current={date === today() ? "date" : undefined}
                    aria-label={formatCalendar(date, "full")}
                    onClick={() => {
                      change({ day: date });
                      setOpen(false);
                    }}
                    className={cn(
                      "flex h-9 items-center justify-center rounded-lg text-[13px] tabular-nums outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring/60",
                      date === day
                        ? "bg-primary font-medium text-primary-foreground"
                        : "hover:bg-surface-hover",
                      date !== day &&
                        date.slice(0, 7) !== cursor.slice(0, 7) &&
                        "text-muted-foreground",
                      date !== day &&
                        date === today() &&
                        "font-semibold underline underline-offset-4",
                    )}
                  >
                    {Number(date.slice(8))}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </PopoverContent>
      </Popover>
      <Select
        className="w-24"
        aria-label={t("dateTime.hour")}
        disabled={disabled}
        value={hour}
        onValueChange={(next) => change({ hour: next })}
        options={Array.from({ length: 24 }, (_, index) => ({
          value: index,
          label: formatCalendar(`${day}T${pad(index)}`, "hour"),
        }))}
      />
      <Select
        className="w-20"
        aria-label={t("dateTime.minute")}
        disabled={disabled}
        value={minute}
        onValueChange={(next) => change({ minute: next })}
        options={Array.from({ length: 60 }, (_, index) => ({
          value: index,
          label: pad(index),
        }))}
      />
    </div>
  );
}

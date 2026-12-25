import { useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { fieldClass } from "@/components/ui/field";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";

const swatches = [
  ["white", "#ffffff"],
  ["black", "#000000"],
  ["yellow", "#ffe14d"],
  ["orange", "#ff9f43"],
  ["red", "#ff5c5c"],
  ["green", "#4ade80"],
  ["cyan", "#4dd8ff"],
  ["blue", "#5b8cff"],
] as const;
const isColor = (text: string) => /^#[0-9a-fA-F]{6}$/.test(text);

/** The app's own color control: common colors, or a typed code. */
export function ColorField({
  value,
  onChange,
  disabled,
  label,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  label: string;
  className?: string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState(value);
  const current = value.toLowerCase();

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (next) setCode(value);
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={`${label}: ${value}`}
          className={cn(
            fieldClass,
            "flex h-9 w-full items-center gap-2 text-start hover:bg-surface-hover",
            className,
          )}
        >
          <span
            className="size-4 shrink-0 rounded-full border border-border"
            style={{ backgroundColor: value }}
          />
          <span dir="ltr" className="flex-1 truncate uppercase tabular-nums">
            {value}
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-56 gap-3 p-3" aria-label={label}>
        <div className="grid grid-cols-4 gap-2">
          {swatches.map(([name, color]) => (
            <button
              key={name}
              type="button"
              aria-label={t(`color.${name}`)}
              title={t(`color.${name}`)}
              aria-pressed={current === color}
              onClick={() => {
                onChange(color);
                setOpen(false);
              }}
              className="flex h-9 items-center justify-center rounded-lg border border-border outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
              style={{ backgroundColor: color }}
            >
              {current === color && (
                <Check
                  className={cn(
                    "size-4",
                    name === "black" ? "text-white" : "text-black",
                  )}
                />
              )}
            </button>
          ))}
        </div>
        <label className="space-y-1.5 text-xs text-muted-foreground">
          <span className="block">{t("color.code")}</span>
          <input
            dir="ltr"
            className={cn(fieldClass, "h-9 w-full uppercase")}
            value={code}
            maxLength={7}
            spellCheck={false}
            aria-invalid={!isColor(code)}
            onChange={(event) => {
              setCode(event.target.value);
              if (isColor(event.target.value)) onChange(event.target.value);
            }}
          />
        </label>
      </PopoverContent>
    </Popover>
  );
}

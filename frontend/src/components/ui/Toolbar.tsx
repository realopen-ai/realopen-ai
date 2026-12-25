import type { ReactNode } from "react";
import { Search, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";

/** The search field of every page. Use it instead of a styled input. */
export function SearchField({
  value,
  onChange,
  label,
  autoFocus,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  /** Placeholder and accessible name. */
  label: string;
  autoFocus?: boolean;
  className?: string;
}) {
  const t = useT();
  return (
    <div className={cn("relative min-w-45 flex-1", className)}>
      <Search
        aria-hidden="true"
        className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
      />
      <input
        type="search"
        aria-label={label}
        placeholder={label}
        maxLength={500}
        autoFocus={autoFocus}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-9 w-full rounded-lg border border-border/70 bg-background ps-9 pe-9 text-[13px] text-foreground outline-none transition-colors placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/60 [&::-webkit-search-cancel-button]:hidden"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label={t("common.clearSearch")}
          className="absolute end-1.5 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
        >
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}

/**
 * The row above a list. The order is the same on every page: search or
 * filters, then the count, then the actions with the main one last.
 */
export function Toolbar({
  children,
  count,
  actions,
  className,
}: {
  children?: ReactNode;
  count?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex min-h-9 flex-wrap items-center gap-2", className)}>
      {children}
      {(count || actions) && (
        <div className="ms-auto flex shrink-0 items-center gap-2">
          {count && (
            <p className="px-1 text-xs tabular-nums text-muted-foreground">
              {count}
            </p>
          )}
          {actions}
        </div>
      )}
    </div>
  );
}

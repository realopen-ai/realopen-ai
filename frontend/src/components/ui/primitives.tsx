import { useEffect, useRef, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

/**
 * Shared visual primitives.
 *
 * These establish the app-wide rhythm:
 *  - PageHeader: title (22px semibold) + optional description + actions
 *  - PageTabs: underlined tabs between the views of one page
 *  - SectionHeader: section titles (15px medium) with optional action
 *  - EmptyState: quiet, intentional empty states
 *  - StatusDot: colored dot + label (replaces pill badges for statuses)
 *  - PageContainer: deliberate content width per page type
 *
 * Use these instead of re-deriving layout in each screen.
 */

/** A resting surface: tone and a faint border, never a shadow. */
export const cardClass = "min-w-0 rounded-2xl border border-border/70 bg-card";

/* ── Page container ──────────────────────────────────────────── */

type PageWidth = "narrow" | "list" | "wide" | "full";

const widthClass: Record<PageWidth, string> = {
  /** Settings-like pages (~880px) */
  narrow: "max-w-[880px]",
  /** Brain lists (~1080px) */
  list: "max-w-[1080px]",
  /** Workspace grids (~1200px) */
  wide: "max-w-[1200px]",
  /** Coding workspace etc. */
  full: "max-w-none",
};

export function PageContainer({
  width = "list",
  className,
  children,
}: {
  width?: PageWidth;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "mx-auto w-full px-6 lg:px-10 py-8 lg:py-10",
        widthClass[width],
        className,
      )}
    >
      {children}
    </div>
  );
}

/* ── Page header ─────────────────────────────────────────────── */

export function PageHeader({
  title,
  description,
  actions,
  leading,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  /** Sits before the title, such as the mobile menu button. */
  leading?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "mb-8 flex flex-wrap items-start gap-x-3 gap-y-4 sm:flex-nowrap",
        className,
      )}
    >
      {leading}
      <div className="min-w-0 flex-1">
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-foreground leading-tight">
          {title}
        </h1>
        {description && (
          <p className="mt-1.5 text-[14px] text-muted-foreground leading-relaxed">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex shrink-0 items-center gap-2 max-sm:w-full">
          {actions}
        </div>
      )}
    </div>
  );
}

/* ── Page tabs ───────────────────────────────────────────────── */

export interface PageTab<T extends string> {
  key: T;
  label: ReactNode;
  icon?: LucideIcon;
  /** Address of the view. Without it, `onSelect` is called. */
  to?: string;
}

export function PageTabs<T extends string>({
  tabs,
  active,
  onSelect,
  label,
  className,
}: {
  tabs: PageTab<T>[];
  active: T;
  onSelect?: (key: T) => void;
  label: string;
  className?: string;
}) {
  const bar = useRef<HTMLElement>(null);
  // On phones the chosen tab can lie outside of the bar. scrollIntoView would
  // move the page as well.
  useEffect(() => {
    const nav = bar.current;
    const current = nav?.querySelector("[aria-current]");
    if (!nav || !current) return;
    const outer = nav.getBoundingClientRect();
    const inner = current.getBoundingClientRect();
    if (inner.left < outer.left || inner.right > outer.right)
      nav.scrollLeft +=
        inner.left - outer.left - (outer.width - inner.width) / 2;
  }, [active]);
  return (
    <nav
      ref={bar}
      aria-label={label}
      className={cn(
        "scrollbar-none flex items-center gap-1 overflow-x-auto border-b border-border",
        className,
      )}
    >
      {tabs.map(({ key, label: text, icon: Icon, to }) => {
        const current = key === active;
        const props = {
          "aria-current": current ? ("page" as const) : undefined,
          className: cn(
            "relative inline-flex h-10 shrink-0 items-center gap-2 px-3 text-[13.5px] font-medium transition-colors first:ps-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60",
            current
              ? "text-foreground after:absolute after:inset-x-3 first:after:start-0 after:bottom-0 after:h-0.5 after:rounded-full after:bg-primary"
              : "text-muted-foreground hover:text-foreground",
          ),
          children: (
            <>
              {Icon && (
                <Icon className={cn("size-4", current && "text-primary")} />
              )}
              {text}
            </>
          ),
        };
        return to ? (
          <Link key={key} to={to} {...props} />
        ) : (
          <button
            key={key}
            type="button"
            onClick={() => onSelect?.(key)}
            {...props}
          />
        );
      })}
    </nav>
  );
}

/* ── Section header ──────────────────────────────────────────── */

export function SectionHeader({
  title,
  description,
  actions,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn("flex items-center justify-between gap-3 mb-4", className)}
    >
      <div className="min-w-0">
        <h2 className="text-[15px] font-medium text-foreground leading-snug">
          {title}
        </h2>
        {description && (
          <p className="mt-0.5 text-[13px] text-muted-foreground">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex items-center gap-1.5 shrink-0">{actions}</div>
      )}
    </div>
  );
}

/* ── Empty state ─────────────────────────────────────────────── */

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center text-center py-16 px-6",
        className,
      )}
    >
      {icon && (
        <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-secondary text-muted-foreground [&_svg]:size-5">
          {icon}
        </div>
      )}
      <p className="text-[15px] font-medium text-foreground">{title}</p>
      {description && (
        <p className="mt-1.5 max-w-105 text-[13.5px] text-muted-foreground leading-relaxed">
          {description}
        </p>
      )}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

/* ── Status dot ──────────────────────────────────────────────── */

type StatusTone = "success" | "warning" | "danger" | "neutral" | "running";

const toneDot: Record<StatusTone, string> = {
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  neutral: "bg-muted-foreground/50",
  running: "bg-success",
};

const toneText: Record<StatusTone, string> = {
  success: "text-muted-foreground",
  warning: "text-muted-foreground",
  danger: "text-danger",
  neutral: "text-muted-foreground",
  running: "text-muted-foreground",
};

export function StatusDot({
  tone = "neutral",
  label,
  pulse = false,
  className,
}: {
  tone?: StatusTone;
  label?: ReactNode;
  pulse?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs",
        toneText[tone],
        className,
      )}
    >
      <span className="relative flex h-1.75 w-1.75 shrink-0">
        {pulse && (
          <span
            className={cn(
              "absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping",
              toneDot[tone],
            )}
          />
        )}
        <span
          className={cn(
            "relative inline-flex h-1.75 w-1.75 rounded-full",
            toneDot[tone],
            pulse && "animate-pulse",
          )}
        />
      </span>
      {label && <span className="truncate">{label}</span>}
    </span>
  );
}

/* ── Filter chip (compact, interactive) ─────────────────────── */

export function FilterChip({
  active,
  children,
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean }) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex h-7 items-center rounded-md px-2.5 text-[12.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
        active
          ? "bg-primary/15 text-foreground"
          : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
        className,
      )}
      {...props}
    >
      {children}
    </button>
  );
}

/* ── Segmented control ───────────────────────────────────────── */

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  icon?: ReactNode;
  disabled?: boolean;
}

/** One choice out of a few that change what the same area shows. */
export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  className,
}: {
  value: T;
  options: SegmentedOption<T>[];
  onChange: (value: T) => void;
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "inline-flex h-8 max-w-full items-center rounded-lg bg-secondary p-0.5",
        className,
      )}
      role="group"
      aria-label={ariaLabel}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={value === option.value}
          disabled={option.disabled}
          onClick={() => onChange(option.value)}
          className={cn(
            "inline-flex h-7 grow items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[12.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50 [&_svg]:size-3.5 [&_svg]:shrink-0",
            value === option.value
              ? "bg-background text-foreground shadow-sm"
              : "text-muted-foreground enabled:hover:text-foreground",
          )}
        >
          {option.icon}
          {option.label}
        </button>
      ))}
    </div>
  );
}

/* ── List row separator style helper ────────────────────────── */

export const listRowClass =
  "group/row flex items-center gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-surface-hover";

export const listSeparatorClass = "divide-y divide-border/50";

/* ── Switch ──────────────────────────────────────────────────── */

export function Switch({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative h-5.5 w-10 shrink-0 rounded-full transition-colors",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
        checked
          ? "bg-primary"
          : "bg-muted-foreground/45 hover:bg-muted-foreground/60",
        disabled && "cursor-not-allowed opacity-50",
      )}
    >
      <span
        className={cn(
          "absolute start-0.5 top-0.5 h-4.5 w-4.5 rounded-full bg-background shadow-sm transition-transform",
          checked && "translate-x-4.5 rtl:-translate-x-4.5",
        )}
      />
    </button>
  );
}

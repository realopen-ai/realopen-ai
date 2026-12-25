import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { SegmentedControl } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

/**
 * The frame every Studio mode sits in. Keeping the toolbar, columns and
 * preview here is what stops the layout from moving between modes.
 */

/** Reserves the scrollbar's room, so short and long modes line up. */
export const studioGutter = "overflow-hidden [scrollbar-gutter:stable]";

export const studioColumns =
  "grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_220px]";

/** For modes without a history column. */
export const studioWideColumns =
  "grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]";

export const studioPanelTitle = "text-[13.5px] font-medium text-foreground";

const canvasHeight = "min-h-[min(50dvh,400px)]";

/** One fixed-height row: the views of a mode at the start, its state at the end. */
export function StudioToolbar({
  children,
  aside,
}: {
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <div className={cn("shrink-0", studioGutter)}>
      <div className="mx-auto w-full max-w-360 px-4 pt-4 sm:px-6">
        <div className="flex h-8 items-center gap-3">
          {children}
          {aside && (
            <div className="ms-auto flex min-w-0 items-center gap-2 text-xs text-muted-foreground max-sm:hidden">
              {aside}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function StudioScroll({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
      <div className="mx-auto w-full max-w-360 space-y-3 px-4 pb-4 pt-3 sm:px-6">
        {children}
      </div>
    </div>
  );
}

/** Form or result, on screens too narrow for both. */
export function StudioViewSwitch<T extends string>({
  value,
  options,
  onChange,
  label,
  aside,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
  /** The toolbar's state, which has no room in the toolbar on phones. */
  aside?: ReactNode;
}) {
  return (
    <div className="flex h-8 items-center gap-3 lg:hidden">
      <SegmentedControl
        ariaLabel={label}
        value={value}
        options={options}
        onChange={onChange}
      />
      {aside && (
        <div className="ms-auto min-w-0 truncate text-xs text-muted-foreground sm:hidden">
          {aside}
        </div>
      )}
    </div>
  );
}

export function StudioError({ children }: { children: ReactNode }) {
  return (
    <p
      role="alert"
      className="rounded-xl border border-danger/30 bg-danger/5 px-3 py-2 text-[13px] text-danger"
    >
      {children}
    </p>
  );
}

/** Title row of a preview. */
export function StudioPreviewHeader({
  title,
  children,
}: {
  title: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex min-h-12 flex-wrap items-center gap-2 border-b border-border/60 px-4 py-2">
      <h2 className={studioPanelTitle}>{title}</h2>
      {children}
    </div>
  );
}

export function StudioCanvas({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-3 px-5 py-8 text-center",
        canvasHeight,
        className,
      )}
    >
      {children}
    </div>
  );
}

/** What a preview shows before there is a result. */
export function StudioEmpty({
  icon: Icon,
  spinning = false,
  title,
  hint,
  children,
}: {
  icon: LucideIcon;
  spinning?: boolean;
  title?: string;
  hint: string;
  children?: ReactNode;
}) {
  return (
    <StudioCanvas>
      <Icon
        className={cn(
          "size-9 text-muted-foreground",
          spinning && "animate-spin",
        )}
        strokeWidth={1.5}
      />
      {title && <h3 className="text-[15px] font-medium">{title}</h3>}
      <p className="max-w-sm text-[13px] leading-relaxed text-muted-foreground">
        {hint}
      </p>
      {children}
    </StudioCanvas>
  );
}

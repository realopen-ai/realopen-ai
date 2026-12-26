import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";

/** What went wrong on a page. Stays in view while the list below scrolls. */
export function PageError({
  children,
  onRetry,
  className,
}: {
  children: ReactNode;
  onRetry?: () => void;
  className?: string;
}) {
  const t = useT();
  return (
    <div
      role="alert"
      className={cn(
        "sticky top-3 z-20 mb-4 rounded-xl bg-background text-[13px] text-danger shadow-sm",
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/25 bg-danger/5 px-4 py-3">
        <span className="min-w-0 break-words">{children}</span>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="font-medium underline underline-offset-4"
          >
            {t("common.retry")}
          </button>
        )}
      </div>
    </div>
  );
}

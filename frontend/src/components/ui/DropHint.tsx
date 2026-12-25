import { Paperclip } from "lucide-react";
import { t } from "@/store/settingsStore";
import { cn } from "@/lib/utils";

/** Covers the place that takes the files being dragged. */
export function DropHint({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "flex items-center justify-center gap-2 rounded-xl border-2 border-dashed border-primary/60 bg-card/95 text-sm font-medium text-foreground",
        className,
      )}
    >
      <Paperclip className="h-4 w-4" aria-hidden="true" />
      {t("input.dropFiles")}
    </div>
  );
}

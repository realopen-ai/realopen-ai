import type { ModelState } from "@/lib/studioMedia";
import { cn } from "@/lib/utils";

/** Goes beside a model's name; the menu says the same state in words. */
export function ModelDot({ state }: { state: ModelState }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "size-1.75 shrink-0 rounded-full",
        state === "ready"
          ? "bg-success"
          : state === "missing"
            ? "bg-muted-foreground/40"
            : "bg-warning",
      )}
    />
  );
}

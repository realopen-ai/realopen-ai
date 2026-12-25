import { useState } from "react";
import { ImageIcon } from "lucide-react";
import { outsideImageHost } from "@/lib/outsideImage";
import { useT } from "@/store/settingsStore";

/** An image in an answer; one from another website loads only on request. */
export function MarkdownImage({ src, alt }: { src?: string; alt?: string }) {
  const t = useT();
  const [wanted, setWanted] = useState<string>();
  if (!src) return <>{alt}</>;
  const host = outsideImageHost(src, window.location.href);
  if (host === null || wanted === src)
    return <img src={src} alt={alt ?? ""} referrerPolicy="no-referrer" />;
  return (
    <button
      type="button"
      dir="auto"
      title={src}
      onClick={(event) => {
        event.preventDefault(); // the image may be inside a link
        event.stopPropagation();
        setWanted(src);
      }}
      className="inline-flex max-w-full items-center gap-2 rounded-lg border border-border/60 bg-card/60 px-3 py-1.5 text-start text-[13px] text-foreground transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
    >
      <ImageIcon className="size-4 shrink-0 text-muted-foreground" />
      <span className="min-w-0 break-words">
        {alt && <span className="block">{alt}</span>}
        <span className="block text-[12px] text-muted-foreground">
          {t("common.showOutsideImage", { host })}
        </span>
      </span>
    </button>
  );
}

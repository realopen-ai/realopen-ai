import { errorText } from "@/lib/errorText";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type TouchEvent,
} from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Download,
  LayoutGrid,
  Loader2,
  StickyNote,
  X,
} from "lucide-react";
import {
  artifactsApi,
  type ArtifactDetail,
  type PinnedArtifact,
} from "@/api/artifactsClient";
import { useSettingsStore, useT } from "@/store/settingsStore";
import { ArtifactChatMenu } from "@/components/workspace/ArtifactChatMenu";
import { cn } from "@/lib/utils";

/** Formats the in-app document viewer supports. */
export type ViewerFormat = "pptx" | "pdf" | "docx" | "xlsx";

/**
 * Modal for viewing documents (PPTX / PDF / DOCX / XLSX) as page images.
 *
 * The backend renders every page as a JPEG (PPTX/DOCX/XLSX via LibreOffice,
 * PDF directly via PyMuPDF — all cached server-side) and exposes:
 *   GET /api/reports/{reportId}/slides?format=pptx|pdf|docx|xlsx → manifest
 *   GET /api/reports/{reportId}/slides/{n}                 → page JPEG
 *   GET /api/reports/{reportId}/slides/{n}?variant=thumb   → thumbnail
 *
 * Spreadsheets are paginated by the workbook's print setup (landscape,
 * fit-to-width, repeated header rows — written by the excel_gen service),
 * so an XLSX preview reads like a print preview of the workbook.
 *
 * This component fetches the manifest on open and presents the document
 * with prev/next controls, a page indicator, a collapsible thumbnail
 * filmstrip, a speaker-notes panel (PPTX decks that carry notes only),
 * keyboard navigation (←/→, Home/End, Esc, N for notes), touch swipe,
 * and adjacent-page preloading.
 */

type SlideInfo = {
  index: number;
  url: string;
  thumb_url: string;
  /** Per-slide speaker notes ("" when the slide has none). */
  notes?: string;
};

type SlidesManifest = {
  report_id: string;
  count: number;
  width: number;
  height: number;
  slides: SlideInfo[];
};

export function FileViewerModal({
  reportId,
  filename,
  downloadUrl,
  format = "pptx",
  artifact,
  artifactVersion,
  beforeUseInChat,
  onClose,
  embedded = false,
  shortcutsEnabled = true,
}: {
  reportId: string;
  filename: string;
  downloadUrl: string;
  /** Deliverable format — selects the backend rendering pipeline. */
  format?: ViewerFormat;
  artifact?: ArtifactDetail;
  artifactVersion?: PinnedArtifact;
  beforeUseInChat?: () => boolean | Promise<boolean>;
  onClose: () => void;
  embedded?: boolean;
  shortcutsEnabled?: boolean;
}) {
  const t = useT();
  // Pages follow the direction of the interface, like the strip below them.
  const rightToLeft = useSettingsStore((state) => state.language) === "ar";
  const [manifest, setManifest] = useState<SlidesManifest | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState(1); // 1-based
  const [loadedUrl, setLoadedUrl] = useState<string>();
  const [showThumbs, setShowThumbs] = useState(true);
  const [showNotes, setShowNotes] = useState(true);
  const [retryCount, setRetryCount] = useState(0);
  const [loadedArtifact, setLoadedArtifact] = useState<ArtifactDetail>();
  const artifactId = artifactVersion?.artifact_id;
  const version = artifactVersion?.version;
  useEffect(() => {
    if (!artifactId || !version) return;
    const controller = new AbortController();
    void artifactsApi
      .detail(artifactId, version, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted) setLoadedArtifact(detail);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [artifactId, version]);
  const source =
    artifact ??
    (loadedArtifact?.id === artifactId &&
    loadedArtifact?.selected_version === version
      ? loadedArtifact
      : undefined);
  const sourceSection =
    (manifest &&
      source?.outline.sections.find(
        (part) =>
          (format === "pptx" && part.slide === current) ||
          (source.kind === "upload" &&
            format === "pdf" &&
            part.page === current),
      )) ||
    undefined;

  const filmstripRef = useRef<HTMLDivElement>(null);
  const touchStartX = useRef<number | null>(null);

  const count = manifest?.count ?? 0;
  const hasAnyNotes =
    manifest?.slides.some((s) => (s.notes ?? "").trim().length > 0) ?? false;
  // PPTX decks have "slides"; PDF/DOCX/XLSX documents have "pages".
  const pageLabel = (page: number) =>
    t(format === "pptx" ? "viewer.slide" : "viewer.page", {
      current: page,
      count,
    });

  // ── Fetch the slide manifest ────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;

    setLoading(true);
    setError(null);
    setManifest(null);
    setCurrent(1);

    fetch(`/api/reports/${reportId}/slides?format=${format}`)
      .then(async (res) => {
        if (!res.ok) {
          const body = await res.json().catch(() => null);
          throw new Error(body?.detail ?? `HTTP ${res.status}`);
        }
        return res.json();
      })
      .then((data: SlidesManifest) => {
        if (cancelled) return;
        setManifest(data);
        setCurrent(1);
        setLoading(false);
      })
      .catch((e: Error) => {
        if (cancelled) return;
        setError(errorText(e, t("viewer.failed")));
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [reportId, format, retryCount]);

  // ── Navigation ──────────────────────────────────────────────────────
  const goTo = useCallback(
    (n: number) => {
      setCurrent(Math.min(Math.max(1, n), Math.max(count, 1)));
    },
    [count],
  );
  const next = useCallback(() => goTo(current + 1), [goTo, current]);
  const prev = useCallback(() => goTo(current - 1), [goTo, current]);

  // Preload adjacent slides for instant prev/next.
  useEffect(() => {
    if (!manifest) return;
    for (const n of [current + 1, current - 1]) {
      const slide = manifest.slides[n - 1];
      if (slide) {
        const img = new Image();
        img.src = slide.url;
      }
    }
  }, [manifest, current]);

  // ── Keyboard controls ───────────────────────────────────────────────
  useEffect(() => {
    if (!shortcutsEnabled) return;
    const handleKey = (e: KeyboardEvent) => {
      if (
        e.defaultPrevented ||
        (embedded &&
          e.key !== "Escape" &&
          !(
            e.target instanceof Element &&
            e.target.closest("[data-file-viewer]")
          )) ||
        (e.target instanceof Element && e.target.closest('[role="menu"]'))
      )
        return;
      if (e.key === "Escape") {
        onClose();
      } else if (
        e.key === (rightToLeft ? "ArrowLeft" : "ArrowRight") ||
        e.key === "PageDown" ||
        e.key === " "
      ) {
        e.preventDefault();
        next();
      } else if (
        e.key === (rightToLeft ? "ArrowRight" : "ArrowLeft") ||
        e.key === "PageUp"
      ) {
        e.preventDefault();
        prev();
      } else if (e.key === "Home") {
        goTo(1);
      } else if (e.key === "End") {
        goTo(count);
      } else if (
        (e.key === "n" || e.key === "N") &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        setShowNotes((s) => !s);
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [
    next,
    prev,
    goTo,
    onClose,
    count,
    embedded,
    shortcutsEnabled,
    rightToLeft,
  ]);

  // ── Keep the active thumbnail visible in the filmstrip ─────────────
  useEffect(() => {
    if (!showThumbs || !filmstripRef.current) return;
    const active = filmstripRef.current.querySelector<HTMLElement>(
      `[data-slide-thumb="${current}"]`,
    );
    active?.scrollIntoView({
      behavior: "smooth",
      inline: "center",
      block: "nearest",
    });
  }, [current, showThumbs, manifest]);

  // ── Touch swipe ─────────────────────────────────────────────────────
  const onTouchStart = (e: TouchEvent<HTMLDivElement>) => {
    touchStartX.current = e.touches[0]?.clientX ?? null;
  };
  const onTouchEnd = (e: TouchEvent<HTMLDivElement>) => {
    if (touchStartX.current === null) return;
    const endX = e.changedTouches[0]?.clientX ?? touchStartX.current;
    const delta = endX - touchStartX.current;
    if (Math.abs(delta) > 40) {
      if (delta < 0 !== rightToLeft) next();
      else prev();
    }
    touchStartX.current = null;
  };

  const currentSlide = manifest?.slides[current - 1] ?? null;
  // Compared by address: a preloaded image can finish before any effect runs.
  const slideLoaded = !!currentSlide && loadedUrl === currentSlide.url;
  const currentNotes = (currentSlide?.notes ?? "").trim();
  const atFirst = current <= 1;
  const atLast = current >= count;

  return (
    <div
      className={
        embedded
          ? "h-full"
          : "fixed inset-0 z-50 flex items-center justify-center"
      }
      data-file-viewer
    >
      {/* Backdrop */}
      {!embedded && (
        <div
          className="absolute inset-0 bg-black/70 backdrop-blur-sm"
          onClick={onClose}
        />
      )}

      {/* Modal */}
      <div
        className={cn(
          "relative flex w-full flex-col overflow-hidden bg-card",
          embedded
            ? "h-full"
            : "mx-4 h-[90vh] max-w-5xl rounded-xl border border-border/60 shadow-[0_24px_70px_-12px_var(--color-shadow-strong)] animate-modal-in",
        )}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div
          className={cn(
            "flex items-center gap-3 px-4 py-2.5 border-b border-border/60 shrink-0",
            embedded && "flex-wrap",
          )}
        >
          <p className="text-[13.5px] font-medium text-foreground truncate flex-1">
            {filename}
          </p>

          {/* Page indicator */}
          {manifest && count > 0 && (
            <div
              dir="ltr"
              className="flex items-center gap-1 text-[12px] tabular-nums text-muted-foreground shrink-0 px-1"
            >
              <span className="text-foreground font-semibold">{current}</span>
              <span>/</span>
              <span>{count}</span>
            </div>
          )}

          {/* Speaker-notes toggle */}
          {manifest && hasAnyNotes && (
            <button
              onClick={() => setShowNotes((s) => !s)}
              className={`w-8 h-8 rounded-lg flex items-center justify-center transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 ${
                showNotes
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:text-foreground hover:bg-surface-hover"
              }`}
              title={t(showNotes ? "viewer.hideNotes" : "viewer.showNotes")}
              aria-pressed={showNotes}
              aria-label={t(
                showNotes ? "viewer.hideNotes" : "viewer.showNotes",
              )}
            >
              <StickyNote className="w-4 h-4" />
            </button>
          )}

          {/* Filmstrip toggle */}
          {manifest && count > 1 && (
            <button
              onClick={() => setShowThumbs((s) => !s)}
              className={`w-8 h-8 rounded-lg flex items-center justify-center transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 ${
                showThumbs
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:text-foreground hover:bg-surface-hover"
              }`}
              title={t(
                showThumbs ? "viewer.hideOverview" : "viewer.showOverview",
              )}
              aria-label={t(
                showThumbs ? "viewer.hideOverview" : "viewer.showOverview",
              )}
            >
              <LayoutGrid className="w-4 h-4" />
            </button>
          )}

          {source && (
            <ArtifactChatMenu
              artifact={source}
              section={sourceSection}
              beforeChoose={async () => {
                if (beforeUseInChat && !(await beforeUseInChat())) return false;
                onClose();
                return true;
              }}
            />
          )}
          {/* Download button */}
          <a
            href={downloadUrl}
            download={filename}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[12px] font-medium text-muted-foreground hover:text-foreground hover:bg-surface-hover transition-colors"
            title={t("viewer.download", { format: format.toUpperCase() })}
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{t("images.download")}</span>
          </a>

          {/* Close button */}
          {!embedded && (
            <button
              onClick={onClose}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-surface-hover transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
              aria-label={t("viewer.close")}
              title={t("viewer.close")}
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Body — slide stage */}
        <div
          className="flex-1 relative bg-background/40 overflow-hidden flex items-center justify-center"
          onTouchStart={onTouchStart}
          onTouchEnd={onTouchEnd}
        >
          {/* Converting overlay (first render of the manifest) */}
          {loading && !error && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 z-10 px-8 text-center">
              <Loader2 className="w-6 h-6 text-primary animate-spin" />
              <p className="text-[13px] text-muted-foreground">
                {t("viewer.rendering")}
              </p>
              <p className="text-[11px] text-muted-foreground/80">
                {t("viewer.renderingHelp")}
              </p>
            </div>
          )}

          {/* Error overlay */}
          {error && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 z-10 px-8 text-center">
              <AlertCircle className="w-8 h-8 text-danger" />
              <p className="text-[13px] text-foreground font-medium">
                {t("viewer.failed")}
              </p>
              <p className="text-[12px] text-muted-foreground/70 max-w-md">
                {error}
              </p>
              <div className="flex items-center gap-2 mt-1">
                <button
                  onClick={() => {
                    setError(null);
                    setLoading(true);
                    setRetryCount((c) => c + 1);
                  }}
                  className="px-3 py-1.5 rounded-lg text-[12px] font-medium bg-primary/10 text-primary hover:bg-primary/20 transition-colors"
                >
                  {t("common.retry")}
                </button>
                <a
                  href={downloadUrl}
                  download={filename}
                  className="px-3 py-1.5 rounded-lg text-[12px] font-medium text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                >
                  {t("viewer.downloadInstead")}
                </a>
              </div>
            </div>
          )}

          {/* Slide image + controls */}
          {!error && currentSlide && (
            <>
              {/* Previous button */}
              <button
                onClick={prev}
                disabled={atFirst}
                aria-label={t("viewer.previous")}
                className={`absolute start-2 sm:start-3 z-20 w-10 h-10 rounded-full flex items-center justify-center bg-card border border-border/60 text-muted-foreground shadow-[0_8px_30px_var(--color-shadow-soft)] backdrop-blur transition-all ${
                  atFirst
                    ? "opacity-30 cursor-not-allowed"
                    : "hover:bg-surface-hover hover:text-foreground active:scale-95"
                }`}
              >
                <ChevronLeft className="w-5 h-5 rtl:rotate-180" />
              </button>

              {/* Next button */}
              <button
                onClick={next}
                disabled={atLast}
                aria-label={t("viewer.next")}
                className={`absolute end-2 sm:end-3 z-20 w-10 h-10 rounded-full flex items-center justify-center bg-card border border-border/60 text-muted-foreground shadow-[0_8px_30px_var(--color-shadow-soft)] backdrop-blur transition-all ${
                  atLast
                    ? "opacity-30 cursor-not-allowed"
                    : "hover:bg-surface-hover hover:text-foreground active:scale-95"
                }`}
              >
                <ChevronRight className="w-5 h-5 rtl:rotate-180" />
              </button>

              {/* Per-slide loading spinner (while image decodes) */}
              {!slideLoaded && (
                <div className="absolute inset-0 flex items-center justify-center z-10 pointer-events-none">
                  <Loader2 className="w-6 h-6 text-primary animate-spin" />
                </div>
              )}

              {/* The page */}
              <img
                key={currentSlide.url}
                src={currentSlide.url}
                alt={pageLabel(current)}
                draggable={false}
                onLoad={() => setLoadedUrl(currentSlide.url)}
                onError={() => {
                  // Image missing — offer a retry (re-fetches the manifest).
                  setError(
                    t("viewer.incomplete", { page: pageLabel(current) }),
                  );
                }}
                className={`max-w-full max-h-full object-contain select-none transition-opacity duration-150 px-12 sm:px-14 ${
                  slideLoaded ? "opacity-100" : "opacity-0"
                }`}
              />

              {/* Mobile page badge (desktop shows it in the header) */}
              <div
                dir="ltr"
                className="sm:hidden absolute bottom-2 left-1/2 -translate-x-1/2 px-2.5 py-1 rounded-full bg-card/90 border border-border/60 text-[11px] tabular-nums text-muted-foreground backdrop-blur"
              >
                <span className="text-foreground font-semibold">{current}</span>
                <span> / {count}</span>
              </div>
            </>
          )}
        </div>

        {/* Speaker notes — current slide */}
        {manifest && showNotes && hasAnyNotes && (
          <div
            className="shrink-0 border-t border-border/60 bg-card/80 px-4 py-3"
            role="region"
            aria-label={t("viewer.notes", { page: pageLabel(current) })}
          >
            <div className="flex items-center gap-1.5 mb-1.5">
              <StickyNote className="w-3.5 h-3.5 text-primary shrink-0" />
              <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                {t("viewer.notes", { page: pageLabel(current) })}
              </p>
            </div>
            <div
              className="max-h-24 sm:max-h-32 overflow-y-auto pe-1 text-[13px] leading-relaxed text-foreground/90 whitespace-pre-wrap"
              style={{ scrollbarWidth: "thin" }}
            >
              {currentNotes ? (
                currentNotes
              ) : (
                <span className="italic text-muted-foreground/80">
                  {t("viewer.noNotes")}
                </span>
              )}
            </div>
          </div>
        )}

        {/* Filmstrip — slide overview */}
        {manifest && count > 1 && showThumbs && (
          <div
            ref={filmstripRef}
            className="shrink-0 border-t border-border/60 bg-card overflow-x-auto flex gap-2 px-3 py-2.5"
            style={{ scrollbarWidth: "thin" }}
            role="tablist"
            aria-label={t("viewer.overview")}
          >
            {manifest.slides.map((s) => {
              const active = s.index === current;
              return (
                <button
                  key={s.index}
                  data-slide-thumb={s.index}
                  role="tab"
                  aria-selected={active}
                  aria-label={pageLabel(s.index)}
                  onClick={() => goTo(s.index)}
                  className={`relative shrink-0 w-28 aspect-video rounded-md overflow-hidden border transition-all ${
                    active
                      ? "border-primary ring-2 ring-primary/30"
                      : "border-border/60 opacity-60 hover:opacity-100 hover:border-muted-foreground/40"
                  }`}
                >
                  <img
                    src={s.thumb_url}
                    alt=""
                    loading="lazy"
                    draggable={false}
                    className="w-full h-full object-cover"
                  />
                  {(s.notes ?? "").trim().length > 0 && (
                    <span
                      className="absolute top-0.5 start-0.5 p-0.5 rounded bg-black/70 text-warning"
                      title={t("viewer.hasNotes")}
                      aria-hidden="true"
                    >
                      <StickyNote className="w-2.5 h-2.5" />
                    </span>
                  )}
                  <span className="absolute bottom-0.5 end-0.5 px-1 rounded bg-black/70 text-[10.5px] font-medium tabular-nums text-white">
                    {s.index}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

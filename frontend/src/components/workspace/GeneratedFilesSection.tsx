import { Toolbar } from "@/components/ui/Toolbar";
import { useState, useEffect } from "react";
import {
  FileText,
  Image as ImageIcon,
  FileType,
  FileSpreadsheet,
  Download,
  ExternalLink,
  Loader2,
  Eye,
  FileImage,
} from "lucide-react";
import { EmptyState, FilterChip } from "@/components/ui/primitives";
import { useLibreOffice } from "@/lib/useLibreOffice";
import {
  FileViewerModal,
  type ViewerFormat,
} from "@/components/chat/FileViewerModal";
import { errorText } from "@/lib/errorText";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";
import { formatBytes, formatDate } from "@/lib/format";

interface GeneratedFile {
  filename: string;
  file_type: string;
  deliverable_type: string;
  download_url: string;
  report_id: string | null;
  created_at: number;
  message_id: string | null;
  conversation_id: string | null;
  conversation_title: string | null;
  file_size: number | null;
  original_prompt: string | null;
  thumbnail_url: string | null;
}

const fileTypeConfig: Record<
  string,
  { icon: typeof FileText; tint: string; label: string }
> = {
  pdf: {
    icon: FileText,
    tint: "bg-red-500/10 text-red-600 dark:text-red-400",
    label: "PDF",
  },
  docx: {
    icon: FileText,
    tint: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
    label: "DOCX",
  },
  pptx: {
    icon: FileType,
    tint: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
    label: "PPTX",
  },
  xlsx: {
    icon: FileSpreadsheet,
    tint: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
    label: "XLSX",
  },
  image: {
    icon: ImageIcon,
    tint: "bg-purple-500/10 text-purple-600 dark:text-purple-400",
    label: "Image",
  },
};

/** Thumbnail with onError fallback to a file-type icon.
 */
function FileThumbnail({
  fileType,
  thumbnailUrl,
}: {
  fileType: string;
  thumbnailUrl: string | null;
}) {
  const [thumbError, setThumbError] = useState(false);
  const cfg = fileTypeConfig[fileType] ?? fileTypeConfig.image;
  const Icon = cfg.icon;
  const showThumb = thumbnailUrl && !thumbError;

  if (showThumb) {
    return (
      <div className="h-10 w-14 shrink-0 overflow-hidden rounded-lg bg-secondary ring-1 ring-border/60">
        <img
          src={thumbnailUrl!}
          alt="thumbnail"
          onError={() => setThumbError(true)}
          className="h-full w-full object-cover"
          loading="lazy"
        />
      </div>
    );
  }

  return (
    <div
      className={cn(
        "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg",
        cfg.tint,
      )}
    >
      <Icon className="h-5 w-5" />
    </div>
  );
}

const rowActionClass =
  "flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60";

const PAGE_SIZE = 100;

export function GeneratedFilesSection({
  onOpenConversation,
}: {
  onOpenConversation: (conversationId: string) => void;
}) {
  const t = useT();
  const [files, setFiles] = useState<GeneratedFile[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [filter, setFilter] = useState<string>("all");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [hasMore, setHasMore] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const libreOfficeAvailable = useLibreOffice();
  const [viewingPptx, setViewingPptx] = useState<{
    reportId: string;
    filename: string;
    downloadUrl: string;
    format: ViewerFormat;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void loadFiles(controller.signal);
    return () => controller.abort();
  }, [filter, limit, attempt]);

  async function loadFiles(signal: AbortSignal) {
    // The files already shown stay in place while more are loaded.
    if (limit === PAGE_SIZE) setIsLoading(true);
    else setIsLoadingMore(true);
    setError("");
    try {
      const params = new URLSearchParams();
      if (filter !== "all") params.set("file_type", filter);
      params.set("limit", String(limit));
      const res = await fetch(
        `/api/workspace/generated-files?${params.toString()}`,
        { signal },
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (signal.aborted) return;
      const found: GeneratedFile[] = data.files ?? [];
      setFiles(found);
      setHasMore(found.length >= limit);
    } catch (reason) {
      // Another filter was chosen: its own request decides what is shown.
      if (signal.aborted) return;
      if (limit === PAGE_SIZE) setFiles([]);
      setError(errorText(reason));
    }
    setIsLoading(false);
    setIsLoadingMore(false);
  }

  const filterButtons = [
    { key: "all", label: t("workspace.common.all") },
    { key: "pdf", label: "PDF" },
    { key: "docx", label: "DOCX" },
    { key: "pptx", label: "PPTX" },
    { key: "xlsx", label: "XLSX" },
  ];

  return (
    <div className="flex h-full flex-col">
      {/* Filter bar */}
      <div className="shrink-0 overflow-hidden pb-1 pt-5 [scrollbar-gutter:stable]">
        <div className="mx-auto w-full max-w-300 px-6 lg:px-10">
          <Toolbar
            count={t(
              files.length === 1
                ? "workspace.generated.fileCount"
                : "workspace.generated.fileCountPlural",
              { count: hasMore ? `${files.length}+` : files.length },
            )}
          >
            <div className="flex flex-wrap gap-1">
              {filterButtons.map((btn) => (
                <FilterChip
                  key={btn.key}
                  active={filter === btn.key}
                  onClick={() => {
                    setFilter(btn.key);
                    setLimit(PAGE_SIZE);
                  }}
                >
                  {btn.label}
                </FilterChip>
              ))}
            </div>
          </Toolbar>
        </div>
      </div>

      {/* File list */}
      <div className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div className="mx-auto w-full max-w-300 px-6 pb-16 pt-4 lg:px-10">
          {error && !isLoading && (
            <div
              role="alert"
              className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/25 bg-danger/5 px-4 py-3 text-[13px] text-danger"
            >
              {error}
              <button
                onClick={() => setAttempt((current) => current + 1)}
                className="font-medium underline underline-offset-4"
              >
                {t("common.retry")}
              </button>
            </div>
          )}
          {isLoading ? (
            <div className="flex items-center justify-center py-16 text-muted-foreground">
              <Loader2 className="h-5 w-5 animate-spin" />
            </div>
          ) : files.length === 0 && error ? null : files.length === 0 ? (
            <EmptyState
              icon={<FileImage />}
              title={t("workspace.generated.empty")}
              description={t("workspace.generated.emptyDescription")}
              className="rounded-xl"
            />
          ) : (
            <div className="overflow-hidden rounded-xl border border-border/60 bg-card">
              <ul className="divide-y divide-border/50">
                {files.map((file, i) => {
                  const date = formatDate(file.created_at * 1000);
                  const size = file.file_size
                    ? formatBytes(file.file_size)
                    : "";
                  return (
                    <li
                      key={i}
                      className="group flex items-center gap-4 px-4 py-3 transition-colors hover:bg-surface-hover"
                    >
                      <FileThumbnail
                        fileType={file.file_type}
                        thumbnailUrl={file.thumbnail_url}
                      />

                      {/* File info */}
                      <div className="min-w-0 flex-1">
                        <p
                          dir="auto"
                          className="align-interface truncate text-[13.5px] font-medium text-foreground"
                        >
                          {file.filename}
                        </p>
                        <p
                          dir="auto"
                          className="align-interface mt-0.5 truncate text-xs text-muted-foreground"
                        >
                          {date} ·{" "}
                          {t(
                            `workspace.generated.type.${file.deliverable_type}`,
                          )}
                          {size ? ` · ${size}` : ""}
                        </p>
                        {file.conversation_title && (
                          <p className="mt-0.5 truncate text-xs text-muted-foreground">
                            {t("workspace.generated.from", {
                              title: file.conversation_title,
                            })}
                          </p>
                        )}
                      </div>

                      {/* Actions — quiet until hover */}
                      <div className="flex shrink-0 items-center gap-0.5 opacity-60 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
                        {file.conversation_id && (
                          <button
                            onClick={() =>
                              file.conversation_id &&
                              onOpenConversation(file.conversation_id)
                            }
                            className={rowActionClass}
                            title={t("workspace.generated.openConversation")}
                            aria-label={t(
                              "workspace.generated.openConversationFor",
                              { filename: file.filename },
                            )}
                          >
                            <ExternalLink className="h-4 w-4" />
                          </button>
                        )}
                        {file.report_id &&
                          (file.file_type === "pdf" || libreOfficeAvailable) &&
                          ["pdf", "docx", "pptx", "xlsx"].includes(
                            file.file_type,
                          ) && (
                            <button
                              onClick={() =>
                                setViewingPptx({
                                  reportId: file.report_id!,
                                  filename: file.filename,
                                  downloadUrl: file.download_url,
                                  format: file.file_type as ViewerFormat,
                                })
                              }
                              className={rowActionClass}
                              title={
                                file.file_type === "pptx"
                                  ? t("tool.detail.viewPresentation")
                                  : file.file_type === "xlsx"
                                    ? t("tool.detail.viewSpreadsheet")
                                    : t("tool.detail.viewDocument")
                              }
                              aria-label={t("workspace.generated.viewFile", {
                                filename: file.filename,
                              })}
                            >
                              <Eye className="h-4 w-4" />
                            </button>
                          )}
                        <a
                          href={file.download_url}
                          download={file.filename}
                          className={rowActionClass}
                          title={t("tool.detail.download")}
                          aria-label={t("tool.detail.downloadFile", {
                            filename: file.filename,
                          })}
                        >
                          <Download className="h-4 w-4" />
                        </a>
                      </div>
                    </li>
                  );
                })}
              </ul>
              {hasMore && (
                <button
                  onClick={() => setLimit((current) => current + PAGE_SIZE)}
                  disabled={isLoadingMore}
                  className="flex h-11 w-full items-center justify-center gap-2 border-t border-border/50 text-[13px] text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground disabled:opacity-60"
                >
                  {isLoadingMore && (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  )}
                  {t("lens.loadMore")}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Document Viewer Modal (PPTX / PDF / DOCX / XLSX) */}
      {viewingPptx && (
        <FileViewerModal
          reportId={viewingPptx.reportId}
          filename={viewingPptx.filename}
          downloadUrl={viewingPptx.downloadUrl}
          format={viewingPptx.format}
          onClose={() => setViewingPptx(null)}
        />
      )}
    </div>
  );
}

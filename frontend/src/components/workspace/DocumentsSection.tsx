import { PageError } from "@/components/ui/PageError";
import { SearchField, Toolbar } from "@/components/ui/Toolbar";
import { Select } from "@/components/ui/select";
import { FileButton } from "@/components/ui/FileButton";
import { digestText } from "@/lib/digestProgress";
import { errorText } from "@/lib/errorText";
import { confirmDialog } from "@/lib/appDialogs";
import { useState, useEffect, useCallback, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { getDocument } from "@/api/documentsClient";
import {
  Upload,
  Download,
  Trash2,
  Globe,
  Lock,
  FileText,
  FileSpreadsheet,
  Presentation,
  Table,
  X,
  Check,
  Loader2,
  AlertCircle,
  FolderOpen,
  Files,
  RefreshCw,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { EmptyState, FilterChip } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";
import {
  listDocuments,
  uploadDocumentStream,
  downloadDocument,
  reindexOutdatedDocuments,
  deleteDocument,
  updateDocument,
  documentThumbnailUrl,
  type DocumentDTO,
  type DocumentScope,
  type DigestProgress,
  isImproving,
  isSearchable,
} from "@/api/documentsClient";
import { ConversationPicker } from "@/components/workspace/ConversationPicker";
import { DocumentDetailModal } from "@/components/workspace/DocumentDetailModal";
import { t, useT } from "@/store/settingsStore";
import { DOCUMENT_TYPES, sortDocuments } from "@/lib/attachFiles";
import { type FailedUpload, uploadDocuments } from "@/lib/uploadDocuments";
import { useFileDrop } from "@/lib/useFileDrop";
import { DropHint } from "@/components/ui/DropHint";
import { formatBytes, formatDate } from "@/lib/format";

// ─── Helpers ─────────────────────────────────────────────────────────

/** The notice about older documents was hidden, for this version of the reading. */
const HIDDEN_KEY = "documents-outdated-hidden-3";

function fileExt(name: string): string {
  return name.split(".").pop()?.toLowerCase() || "";
}

// ─── Type groups (filter chips) ──────────────────────────────────────

const TYPE_GROUPS: { key: string; label: string; exts: string[] }[] = [
  { key: "all", label: "All", exts: [] },
  { key: "pdf", label: "PDF", exts: ["pdf"] },
  { key: "word", label: "Word", exts: ["docx", "doc", "docm", "odt", "rtf"] },
  { key: "excel", label: "Excel", exts: ["xlsx", "xls", "xlsm", "ods"] },
  { key: "slides", label: "Slides", exts: ["pptx", "ppt", "pptm", "odp"] },
  { key: "text", label: "Text", exts: ["txt", "md", "markdown"] },
  { key: "data", label: "Data", exts: ["csv", "tsv"] },
];

function typeOf(doc: DocumentDTO): {
  key: string;
  icon: typeof FileText;
  tint: string;
} {
  const ext = fileExt(doc.filename);
  for (const g of TYPE_GROUPS) {
    if (g.exts.includes(ext)) {
      switch (g.key) {
        case "pdf":
          return {
            key: "pdf",
            icon: FileText,
            tint: "bg-red-500/10 text-red-600 dark:text-red-400",
          };
        case "word":
          return {
            key: "word",
            icon: FileText,
            tint: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
          };
        case "excel":
          return {
            key: "excel",
            icon: FileSpreadsheet,
            tint: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
          };
        case "slides":
          return {
            key: "slides",
            icon: Presentation,
            tint: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
          };
        case "text":
          return {
            key: "text",
            icon: FileText,
            tint: "bg-slate-500/10 text-slate-600 dark:text-slate-400",
          };
        case "data":
          return {
            key: "data",
            icon: Table,
            tint: "bg-violet-500/10 text-violet-600 dark:text-violet-400",
          };
      }
    }
  }
  return {
    key: "other",
    icon: FileText,
    tint: "bg-secondary text-muted-foreground",
  };
}

// ─── Sort options ────────────────────────────────────────────────────

type SortKey =
  | "newest"
  | "oldest"
  | "updated"
  | "updated_asc"
  | "name_asc"
  | "name_desc"
  | "size_desc"
  | "size_asc";

const SORT_OPTIONS: { key: SortKey; label: string }[] = [
  { key: "newest", label: "Newest upload" },
  { key: "oldest", label: "Oldest upload" },
  { key: "updated", label: "Recently updated" },
  { key: "updated_asc", label: "Least recently updated" },
  { key: "name_asc", label: "Name A→Z" },
  { key: "name_desc", label: "Name Z→A" },
  { key: "size_desc", label: "Largest size" },
  { key: "size_asc", label: "Smallest size" },
];

function sortDocs(docs: DocumentDTO[], key: SortKey): DocumentDTO[] {
  const list = [...docs];
  switch (key) {
    case "newest":
      return list.sort((a, b) => b.created_at - a.created_at);
    case "oldest":
      return list.sort((a, b) => a.created_at - b.created_at);
    case "updated":
      return list.sort((a, b) => b.updated_at - a.updated_at);
    case "updated_asc":
      return list.sort((a, b) => a.updated_at - b.updated_at);
    case "name_asc":
      return list.sort((a, b) => a.filename.localeCompare(b.filename));
    case "name_desc":
      return list.sort((a, b) => b.filename.localeCompare(a.filename));
    case "size_desc":
      return list.sort((a, b) => b.file_size_bytes - a.file_size_bytes);
    case "size_asc":
      return list.sort((a, b) => a.file_size_bytes - b.file_size_bytes);
  }
}

// ─── RAG status line for cards ───────────────────────────────────────

function RagStatus({ doc }: { doc: DocumentDTO }) {
  useT();
  if (doc.digestion_status === "ready" && !isSearchable(doc)) {
    return (
      <span
        className="inline-flex items-center gap-1 text-xs text-warning"
        title={t("workspace.documents.notSearchableDescription")}
      >
        <AlertCircle className="h-3 w-3" />{" "}
        {t("workspace.documents.notSearchable")}
      </span>
    );
  }
  if (isImproving(doc)) {
    return (
      <span
        className="inline-flex items-center gap-1 text-xs text-success"
        title={t("workspace.documents.improvingDescription")}
      >
        <Loader2 className="h-3 w-3 animate-spin" />{" "}
        {t("workspace.documents.improving")}
      </span>
    );
  }
  if (doc.digestion_status === "ready") {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-success">
        <Check className="h-3 w-3" /> {t("workspace.documents.rag.indexed")}
      </span>
    );
  }
  if (doc.digestion_status === "digesting") {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" />{" "}
        {t("workspace.documents.rag.digesting")}
      </span>
    );
  }
  if (doc.digestion_status === "failed") {
    return (
      <span
        className="inline-flex items-center gap-1 text-xs text-danger"
        title={errorText(doc.digestion_error)}
      >
        <AlertCircle className="h-3 w-3" />{" "}
        {t("workspace.documents.rag.failed")}
      </span>
    );
  }
  if (doc.digestion_status === "not_indexed") {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <X className="h-3 w-3" /> {t("workspace.documents.rag.notIndexed")}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
      <Loader2 className="h-3 w-3 animate-spin" />{" "}
      {t("workspace.documents.rag.pending")}
    </span>
  );
}

// ─── Document card ────────────────────────────────────────────────────

function DocumentCard({
  doc,
  busy,
  onOpen,
  onDownload,
  onDelete,
  onToggleScope,
}: {
  doc: DocumentDTO;
  busy: boolean;
  onOpen: () => void;
  onDownload: () => void;
  onDelete: () => void;
  onToggleScope: () => void;
}) {
  const [thumbError, setThumbError] = useState(false);
  const typeInfo = typeOf(doc);
  const Icon = typeInfo.icon;

  return (
    <div
      className={cn(
        "group relative cursor-pointer overflow-hidden rounded-xl border border-border/60 bg-card transition-colors hover:bg-surface-hover has-[[data-open-document]:focus-visible]:ring-2 has-[[data-open-document]:focus-visible]:ring-ring/60",
        busy && "pointer-events-none opacity-60",
      )}
      onClick={onOpen}
    >
      {/* Thumbnail area */}
      <div className="relative flex aspect-4/3 items-center justify-center overflow-hidden bg-secondary">
        {thumbError ? (
          <div
            className={cn(
              "flex h-12 w-12 items-center justify-center rounded-xl",
              typeInfo.tint,
            )}
          >
            <Icon className="h-6 w-6" />
          </div>
        ) : (
          <img
            src={documentThumbnailUrl(doc.id)}
            alt={t("workspace.documents.previewOf", { name: doc.filename })}
            loading="lazy"
            onError={() => setThumbError(true)}
            className="h-full w-full object-cover object-top"
          />
        )}

        {/* Scope badge */}
        <button
          onClick={(e) => {
            e.stopPropagation();
            onToggleScope();
          }}
          title={
            doc.scope === "public"
              ? t("workspace.documents.publicHint")
              : t("workspace.documents.privateHint")
          }
          className="absolute end-2 top-2 inline-flex items-center gap-1 rounded-md bg-background/80 px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground backdrop-blur-sm transition-colors hover:text-foreground"
        >
          {doc.scope === "public" ? (
            <>
              <Globe className="h-3 w-3" /> {t("workspace.documents.public")}
            </>
          ) : (
            <>
              <Lock className="h-3 w-3" /> {t("workspace.documents.private")}
            </>
          )}
        </button>

        {/* Quick actions (hover on desktop) */}
        <div className="absolute start-2 top-2 flex gap-1 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDownload();
            }}
            title={t("tool.detail.download")}
            aria-label={t("tool.detail.downloadFile", {
              filename: doc.filename,
            })}
            className="flex h-7 w-7 items-center justify-center rounded-lg bg-background/80 text-muted-foreground backdrop-blur-sm transition-colors hover:text-foreground"
          >
            <Download className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            title={t("workspace.common.delete")}
            aria-label={t("workspace.documents.deleteFile", {
              filename: doc.filename,
            })}
            className="flex h-7 w-7 items-center justify-center rounded-lg bg-background/80 text-muted-foreground backdrop-blur-sm transition-colors hover:text-danger"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Info */}
      <div className="p-3.5">
        <button
          type="button"
          data-open-document
          dir="auto"
          onClick={(e) => {
            e.stopPropagation();
            onOpen();
          }}
          className="align-interface block w-full cursor-pointer truncate text-[13.5px] font-medium text-foreground outline-none"
          title={doc.original_filename}
        >
          {doc.filename}
        </button>
        <div className="mt-1.5">
          <RagStatus doc={doc} />
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          {formatBytes(doc.file_size_bytes)} · {formatDate(doc.created_at)}
        </p>
      </div>
    </div>
  );
}

// ─── Upload Dialog (kept from the Brain tab, pptx/ppt now accepted) ──

interface UploadState {
  open: boolean;
  files: File[];
  scope: DocumentScope;
  conversationId: string;
  progress: DigestProgress | null;
  isUploading: boolean;
  error: string | null;
  current: string;
  failed: FailedUpload[];
  added: DocumentDTO[];
}

const initialUpload: UploadState = {
  open: false,
  files: [],
  scope: "public",
  conversationId: "",
  progress: null,
  isUploading: false,
  error: null,
  current: "",
  failed: [],
  added: [],
};

function DialogChrome({
  title,
  onClose,
  closeDisabled,
  children,
}: {
  title: string;
  onClose: () => void;
  closeDisabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <Modal label={title} onClose={onClose} className="max-w-md">
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-border/60 px-4">
        <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={onClose}
          disabled={closeDisabled}
          aria-label={t("common.close")}
        >
          <X />
        </Button>
      </div>
      {children}
    </Modal>
  );
}

function UploadDialog({
  state,
  onFiles,
  onScopeChange,
  onConversationChange,
  onStart,
  onClose,
}: {
  state: UploadState;
  onFiles: (files: File[]) => void;
  onScopeChange: (scope: DocumentScope) => void;
  onConversationChange: (cid: string) => void;
  onStart: () => void;
  onClose: () => void;
}) {
  const { progress, isUploading, error, files, scope, conversationId } = state;
  const { current, failed, added } = state;
  const finished = added.length > 0 && files.length === 0;
  const ready = added.filter(isSearchable);
  const unsearchable = added.filter((doc) => !isSearchable(doc));

  return (
    <DialogChrome
      title={t("workspace.documents.uploadDocument")}
      onClose={onClose}
      closeDisabled={isUploading}
    >
      {/* Body */}
      <div className="max-h-[70vh] space-y-4 overflow-y-auto px-4 py-4">
        {/* File picker */}
        <div>
          <p className="mb-1.5 text-xs font-medium text-foreground">
            {t("workspace.documents.file")}
          </p>
          <div className="flex min-w-0 items-center gap-3">
            <FileButton
              accept={DOCUMENT_TYPES}
              multiple
              onChange={(e) => {
                onFiles(Array.from(e.target.files ?? []));
                // The same file can be chosen again
                e.target.value = "";
              }}
              disabled={isUploading}
            />
            {files.length > 0 && (
              <ul className="max-h-24 min-w-0 flex-1 overflow-y-auto text-xs text-muted-foreground">
                {files.map((file, i) => (
                  <li
                    key={`${file.name}-${i}`}
                    dir="auto"
                    className="align-interface truncate"
                  >
                    {file.name}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {t("workspace.documents.accepted")}
          </p>
        </div>

        {/* Scope radio */}
        <div>
          <label className="mb-1.5 block text-xs font-medium text-foreground">
            {t("workspace.documents.scope")}
          </label>
          <div className="grid grid-cols-2 gap-2">
            <button
              onClick={() => onScopeChange("public")}
              disabled={isUploading}
              className={cn(
                "flex flex-col items-start gap-0.5 rounded-lg border px-3 py-2.5 text-start transition-colors",
                scope === "public"
                  ? "border-primary/40 bg-primary/5"
                  : "border-border/60 hover:bg-surface-hover",
              )}
            >
              <div className="flex items-center gap-1.5">
                <Globe className="h-3.5 w-3.5 text-muted-foreground" />
                <span className="text-[12.5px] font-medium text-foreground">
                  {t("workspace.documents.public")}
                </span>
              </div>
              <span className="text-[11px] text-muted-foreground">
                {t("workspace.documents.publicDescription")}
              </span>
            </button>
            <button
              onClick={() => onScopeChange("private")}
              disabled={isUploading}
              className={cn(
                "flex flex-col items-start gap-0.5 rounded-lg border px-3 py-2.5 text-start transition-colors",
                scope === "private"
                  ? "border-primary/40 bg-primary/5"
                  : "border-border/60 hover:bg-surface-hover",
              )}
            >
              <div className="flex items-center gap-1.5">
                <Lock className="h-3.5 w-3.5 text-muted-foreground" />
                <span className="text-[12.5px] font-medium text-foreground">
                  {t("workspace.documents.private")}
                </span>
              </div>
              <span className="text-[11px] text-muted-foreground">
                {t("workspace.documents.privateDescription")}
              </span>
            </button>
          </div>
        </div>

        {/* Conversation picker (only for private) */}
        {scope === "private" && (
          <div>
            <label className="mb-1.5 block text-xs font-medium text-foreground">
              {t("workspace.documents.attachConversation")}
            </label>
            <ConversationPicker
              value={conversationId}
              onChange={onConversationChange}
              disabled={isUploading}
            />
          </div>
        )}

        {/* Progress bar */}
        {progress && isUploading && (
          <div className="rounded-lg bg-secondary px-3.5 py-3">
            <bdi className="align-interface mb-1 block truncate text-xs text-muted-foreground">
              {current}
            </bdi>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-xs font-medium text-foreground">
                {progress.stage === "error"
                  ? t("workspace.documents.error")
                  : digestText(progress)}
              </span>
              <span className="text-xs text-muted-foreground">
                {progress.percent}%
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-border/60">
              <div
                className={cn(
                  "h-full rounded-full transition-all",
                  progress.stage === "error"
                    ? "bg-danger"
                    : progress.stage === "done"
                      ? "bg-success"
                      : "bg-primary",
                )}
                style={{ width: `${progress.percent}%` }}
              />
            </div>
          </div>
        )}

        {/* Done badge */}
        {unsearchable.length > 0 && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3.5 py-2.5"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div className="text-[12.5px]">
              <p className="font-medium text-warning">
                {t("workspace.documents.notSearchable")}
              </p>
              {unsearchable.map((doc) => (
                <p key={doc.id} className="break-words text-foreground">
                  <bdi>{doc.filename}</bdi>
                </p>
              ))}
              <p className="text-muted-foreground">
                {t("workspace.documents.notSearchableDescription")}
              </p>
            </div>
          </div>
        )}
        {ready.length > 0 && (
          <div className="flex items-start gap-2 rounded-lg border border-success/30 bg-success/5 px-3.5 py-2.5">
            <Check className="mt-0.5 h-4 w-4 shrink-0 text-success" />
            <div className="text-[12.5px]">
              <p className="font-medium text-success">
                {t("workspace.documents.ready")}
              </p>
              {ready.map((doc) => (
                <p key={doc.id} className="break-words text-muted-foreground">
                  <bdi>{doc.filename}</bdi>:{" "}
                  {t(
                    doc.total_chunks === 1
                      ? "workspace.documents.chunkCount_one"
                      : "workspace.documents.chunkCount",
                    { count: doc.total_chunks },
                  )}
                  {doc.total_images > 0
                    ? `, ${t(doc.total_images === 1 ? "workspace.documents.imageCount_one" : "workspace.documents.imageCount", { count: doc.total_images })}`
                    : ""}
                  .
                </p>
              ))}
            </div>
          </div>
        )}

        {/* Error */}
        {(error || failed.length > 0) && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/5 px-3.5 py-2.5"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
            <div className="min-w-0 space-y-1 text-[12.5px] break-words text-danger">
              {error && <p>{error}</p>}
              {failed.map(({ file, message }, i) => (
                <p key={`${file.name}-${i}`}>
                  <bdi>{file.name}</bdi>: {message}
                </p>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="flex h-12 shrink-0 items-center justify-end gap-2 border-t border-border/60 px-4">
        <Button
          variant="ghost"
          size="sm"
          onClick={onClose}
          disabled={isUploading}
        >
          {added.length ? t("common.close") : t("workspace.cancel")}
        </Button>
        {!finished && (
          <Button
            size="sm"
            onClick={onStart}
            disabled={
              isUploading ||
              !files.length ||
              (scope === "private" && !conversationId)
            }
          >
            {isUploading ? (
              <>
                <Loader2 className="animate-spin" />
                {t("workspace.documents.uploading")}
              </>
            ) : (
              <>
                <Upload />
                {t("workspace.documents.uploadDigest")}
              </>
            )}
          </Button>
        )}
      </div>
    </DialogChrome>
  );
}

// ─── Scope dialog (replaces window.prompt for public → private) ──────

function ScopeDialog({
  doc,
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  doc: DocumentDTO;
  busy: boolean;
  error: string;
  onConfirm: (conversationId: string) => void;
  onCancel: () => void;
}) {
  const [cid, setCid] = useState("");

  return (
    <DialogChrome
      title={t("workspace.documents.makePrivate")}
      onClose={onCancel}
    >
      <div className="space-y-3 px-4 py-4">
        <p className="text-[13px] text-muted-foreground">
          {t("workspace.documents.makePrivateDescription", {
            filename: doc.filename,
          })}
        </p>
        <ConversationPicker value={cid} onChange={setCid} disabled={busy} />
        {error && (
          <p role="alert" className="text-[12.5px] text-danger">
            {error}
          </p>
        )}
      </div>
      <div className="flex h-12 shrink-0 items-center justify-end gap-2 border-t border-border/60 px-4">
        <Button variant="ghost" size="sm" onClick={onCancel}>
          {t("workspace.cancel")}
        </Button>
        <Button
          size="sm"
          onClick={() => cid && onConfirm(cid)}
          disabled={!cid || busy}
        >
          {t("workspace.documents.makePrivate")}
        </Button>
      </div>
    </DialogChrome>
  );
}

// ─── DocumentsSection ─────────────────────────────────────────────────

export function DocumentsSection() {
  const [searchParams, setSearchParams] = useSearchParams();
  useT();
  const [docs, setDocs] = useState<DocumentDTO[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [filterScope, setFilterScope] = useState<"all" | DocumentScope>("all");
  const [filterType, setFilterType] = useState("all");
  const [sortKey, setSortKey] = useState<SortKey>("newest");
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [scopeError, setScopeError] = useState("");
  const [upload, setUpload] = useState<UploadState>(initialUpload);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [detailDoc, setDetailDoc] = useState<DocumentDTO | null>(null);
  const sourceDocumentId = searchParams.get("document");
  useEffect(() => {
    if (!sourceDocumentId) return;
    let cancelled = false;
    void getDocument(sourceDocumentId).then((doc) => {
      if (!cancelled && doc) setDetailDoc(doc);
    });
    return () => {
      cancelled = true;
    };
  }, [sourceDocumentId]);
  const [scopeDialog, setScopeDialog] = useState<DocumentDTO | null>(null);

  const refresh = useCallback(async () => {
    try {
      setDocs(await listDocuments());
      setLoadError("");
    } catch (reason) {
      setLoadError(errorText(reason));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // The text of a long scan gets better in the background.
  const improving = docs.some(isImproving);
  const outdated = docs.filter((doc) => doc.outdated).length;
  const [hidden, setHidden] = useState(
    () => localStorage.getItem(HIDDEN_KEY) === "1",
  );
  const [readingAgain, setReadingAgain] = useState(false);
  const readAgain = async () => {
    setReadingAgain(true);
    setError("");
    try {
      await reindexOutdatedDocuments();
      await refresh();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setReadingAgain(false);
    }
  };
  useEffect(() => {
    if (!improving) return;
    const timer = setInterval(() => void refresh(), 20_000);
    return () => clearInterval(timer);
  }, [improving, refresh]);

  // ── Filtering: search + scope + type, then sorting ────────────────
  const typeGroupExts =
    TYPE_GROUPS.find((g) => g.key === filterType)?.exts ?? [];

  const filtered = sortDocs(
    docs.filter((d) => {
      if (filterScope !== "all" && d.scope !== filterScope) return false;
      if (
        typeGroupExts.length > 0 &&
        !typeGroupExts.includes(fileExt(d.filename))
      )
        return false;
      if (
        search &&
        !d.filename.toLowerCase().includes(search.toLowerCase()) &&
        !d.original_filename.toLowerCase().includes(search.toLowerCase()) &&
        !(d.collections ?? []).some((c) =>
          c.toLowerCase().includes(search.toLowerCase()),
        )
      ) {
        return false;
      }
      return true;
    }),
    sortKey,
  );

  // ── Upload handlers ──────────────────────────────────────────────
  const openUpload = () => setUpload({ ...initialUpload, open: true });

  const closeUpload = () => {
    if (upload.isUploading) return;
    setUpload(initialUpload);
  };

  /** Opens the upload window with *files*, or replaces the ones in it. */
  const chooseFiles = (files: File[]) => {
    if (!files.length) return;
    const { documents, refused } = sortDocuments(files);
    setUpload((u) => ({
      ...(u.open ? u : initialUpload),
      open: true,
      files: documents,
      error: refused.length
        ? t("documents.filesRefused", { files: refused.join(", ") })
        : null,
      failed: [],
      added: [],
    }));
  };
  const rootRef = useRef<HTMLDivElement>(null);
  const isDropping = useFileDrop(
    rootRef,
    !upload.isUploading && !detailDoc && !scopeDialog,
    chooseFiles,
  );

  const startUpload = async () => {
    if (!upload.files.length) return;
    if (upload.scope === "private" && !upload.conversationId) {
      setUpload((u) => ({
        ...u,
        error: t("workspace.documents.pickConversation"),
      }));
      return;
    }
    setUpload((u) => ({
      ...u,
      isUploading: true,
      error: null,
      progress: null,
      failed: [],
    }));

    const failed = await uploadDocuments(upload.files, {
      upload: uploadDocumentStream,
      scope: upload.scope,
      conversationId:
        upload.scope === "private" ? upload.conversationId : undefined,
      onProgress: (p) => setUpload((u) => ({ ...u, progress: p })),
      onStart: (file) =>
        setUpload((u) => ({ ...u, current: file.name, progress: null })),
      onAdded: (doc) => {
        setUpload((u) => ({ ...u, added: [...u.added, doc] }));
        refresh();
      },
    });
    // The ones that failed stay, to try them again.
    setUpload((u) => ({
      ...u,
      isUploading: false,
      failed,
      files: failed.map(({ file }) => file),
    }));
  };

  /** Run one change to a document and say so when it did not happen. */
  const change = async (id: string, task: () => Promise<unknown>) => {
    setBusyId(id);
    setError("");
    try {
      await task();
      return true;
    } catch (reason) {
      setError(errorText(reason));
      return false;
    } finally {
      setBusyId(null);
    }
  };

  // ── Delete / scope toggle ─────────────────────────────────────────
  const handleDelete = async (doc: DocumentDTO) => {
    if (
      !(await confirmDialog(
        t("workspace.documents.deleteConfirm", { filename: doc.filename }),
      ))
    )
      return;
    if (!(await change(doc.id, () => deleteDocument(doc.id)))) return;
    if (detailDoc?.id === doc.id) setDetailDoc(null);
    refresh();
  };

  const handleToggleScope = async (doc: DocumentDTO) => {
    if (doc.scope === "public") {
      // Public → private: pick a conversation via the scope dialog
      setScopeError("");
      setScopeDialog(doc);
      return;
    }
    // Private → public: no picker needed
    if (await change(doc.id, () => updateDocument(doc.id, { scope: "public" })))
      refresh();
  };

  const confirmScopeDialog = async (conversationId: string) => {
    if (!scopeDialog) return;
    setBusyId(scopeDialog.id);
    setScopeError("");
    try {
      await updateDocument(scopeDialog.id, {
        scope: "private",
        conversation_id: conversationId,
      });
      setScopeDialog(null);
      refresh();
    } catch (reason) {
      setScopeError(errorText(reason));
    } finally {
      setBusyId(null);
    }
  };

  const hasActiveFilters =
    search !== "" || filterScope !== "all" || filterType !== "all";

  return (
    <div ref={rootRef} className="flex h-full flex-col">
      {isDropping && <DropHint className="fixed inset-4 z-100" />}
      {/* Toolbar */}
      <div className="shrink-0 overflow-hidden pb-1 pt-5 [scrollbar-gutter:stable]">
        <div className="mx-auto w-full max-w-300 space-y-3 px-6 lg:px-10">
          <Toolbar
            count={t(
              filtered.length === 1
                ? "workspace.documents.count"
                : "workspace.documents.countPlural",
              { count: filtered.length },
            )}
            actions={
              <Button onClick={openUpload}>
                <Upload />
                {t("workspace.documents.upload")}
              </Button>
            }
          >
            <SearchField
              className="max-sm:basis-full"
              value={search}
              onChange={setSearch}
              label={t("workspace.documents.search")}
            />
            {/* Scope filter */}
            <Select<"all" | DocumentScope>
              className="w-auto"
              value={filterScope}
              onValueChange={setFilterScope}
              aria-label={t("workspace.documents.filterScope")}
              options={[
                { value: "all", label: t("workspace.documents.allScopes") },
                { value: "public", label: t("workspace.documents.public") },
                { value: "private", label: t("workspace.documents.private") },
              ]}
            />

            {/* Sort */}
            <Select<SortKey>
              className="w-auto"
              value={sortKey}
              onValueChange={setSortKey}
              aria-label={t("workspace.documents.sortOrder")}
              options={SORT_OPTIONS.map((o) => ({
                value: o.key,
                label: t(`workspace.documents.sort.${o.key}`),
              }))}
            />
          </Toolbar>

          {/* Type filter chips */}
          <div className="scrollbar-none flex gap-1 overflow-x-auto">
            {TYPE_GROUPS.map((g) => (
              <FilterChip
                key={g.key}
                active={filterType === g.key}
                onClick={() => setFilterType(g.key)}
              >
                {t(`workspace.documents.type.${g.key}`)}
              </FilterChip>
            ))}
          </div>
        </div>
      </div>

      {/* Document card grid */}
      <div className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div className="mx-auto w-full max-w-300 px-6 pb-16 pt-4 lg:px-10">
          {(error || loadError) && (
            <PageError
              onRetry={
                loadError
                  ? () => {
                      setError("");
                      void refresh();
                    }
                  : undefined
              }
            >
              {error || loadError}
            </PageError>
          )}
          {outdated > 0 && !hidden && (
            <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-border/60 bg-secondary/40 px-4 py-3">
              <div className="min-w-0 flex-1 basis-64">
                <p className="text-[13px] font-medium text-foreground">
                  {outdated === 1
                    ? t("workspace.documents.outdatedOne")
                    : t("workspace.documents.outdated", { count: outdated })}
                </p>
                <p className="text-xs text-muted-foreground">
                  {t("workspace.documents.outdatedDescription")}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void readAgain()}
                  disabled={readingAgain}
                >
                  <RefreshCw className={cn(readingAgain && "animate-spin")} />
                  {t("workspace.documents.readAgain")}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    localStorage.setItem(HIDDEN_KEY, "1");
                    setHidden(true);
                  }}
                >
                  {t("workspace.documents.outdatedHide")}
                </Button>
              </div>
            </div>
          )}
          {loading ? (
            <div className="flex flex-col items-center justify-center gap-2 py-16 text-muted-foreground">
              <Loader2 className="h-5 w-5 animate-spin" />
              <p className="text-[13px]">{t("workspace.documents.loading")}</p>
            </div>
          ) : docs.length === 0 && loadError ? null : filtered.length === 0 ? (
            <EmptyState
              icon={hasActiveFilters ? <FolderOpen /> : <Files />}
              title={
                hasActiveFilters
                  ? t("workspace.documents.emptyFiltered")
                  : t("workspace.documents.empty")
              }
              description={
                hasActiveFilters
                  ? t("workspace.documents.emptyFilteredDescription")
                  : t("workspace.documents.emptyDescription")
              }
              action={
                !hasActiveFilters ? (
                  <Button size="sm" onClick={openUpload}>
                    <Upload />
                    {t("workspace.documents.upload")}
                  </Button>
                ) : undefined
              }
              className="rounded-xl"
            />
          ) : (
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
              {filtered.map((doc) => (
                <DocumentCard
                  key={doc.id}
                  doc={doc}
                  busy={busyId === doc.id}
                  onOpen={() => setDetailDoc(doc)}
                  onDownload={() =>
                    void change(doc.id, () => downloadDocument(doc))
                  }
                  onDelete={() => handleDelete(doc)}
                  onToggleScope={() => handleToggleScope(doc)}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Detail modal */}
      {detailDoc && (
        <DocumentDetailModal
          key={detailDoc.id}
          doc={detailDoc}
          initialPage={
            sourceDocumentId === detailDoc.id
              ? Number(searchParams.get("page")) || 1
              : 1
          }
          onClose={() => {
            setDetailDoc(null);
            if (sourceDocumentId) {
              const params = new URLSearchParams(searchParams);
              params.delete("document");
              params.delete("page");
              params.delete("chunk");
              setSearchParams(params, { replace: true });
            }
          }}
          onChanged={(updated) => {
            if (updated) {
              setDocs((prev) =>
                prev.map((d) => (d.id === updated.id ? updated : d)),
              );
              setDetailDoc(updated);
            } else {
              setDetailDoc(null);
              refresh();
            }
          }}
          onDeleted={(deletedId) => {
            setDetailDoc(null);
            setDocs((prev) => prev.filter((d) => d.id !== deletedId));
          }}
        />
      )}

      {/* Upload Dialog */}
      {upload.open && (
        <UploadDialog
          state={upload}
          onFiles={chooseFiles}
          onScopeChange={(scope) =>
            setUpload((u) => ({ ...u, scope, error: null }))
          }
          onConversationChange={(cid) =>
            setUpload((u) => ({ ...u, conversationId: cid, error: null }))
          }
          onStart={startUpload}
          onClose={closeUpload}
        />
      )}

      {/* Scope dialog (public → private) */}
      {scopeDialog && (
        <ScopeDialog
          doc={scopeDialog}
          busy={busyId === scopeDialog.id}
          error={scopeError}
          onConfirm={confirmScopeDialog}
          onCancel={() => setScopeDialog(null)}
        />
      )}
    </div>
  );
}

import { fieldClass } from "@/components/ui/field";
import { digestText } from "@/lib/digestProgress";
import { errorText } from "@/lib/errorText";
import { confirmDialog } from "@/lib/appDialogs";
import { useState, useEffect, useCallback, useRef } from "react";
import {
  X,
  Check,
  Loader2,
  AlertCircle,
  Download,
  Trash2,
  Pencil,
  ChevronLeft,
  ChevronRight,
  Plus,
  RefreshCw,
  Brain,
  FileText,
  FileSpreadsheet,
  Presentation,
  Table,
  BookOpen,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { artifactsApi, type ArtifactDetail } from "@/api/artifactsClient";
import { ArtifactChatMenu } from "./ArtifactChatMenu";
import { cn } from "@/lib/utils";
import { t, useDirection, useT } from "@/store/settingsStore";
import {
  downloadDocument,
  deleteDocument,
  updateDocument,
  getDocumentPages,
  documentPageUrl,
  getDocument,
  isSearchable,
  reindexDocumentStream,
  removeDocumentKnowledge,
  type DocumentDTO,
  type DigestProgress,
} from "@/api/documentsClient";
import { formatBytes, formatDate } from "@/lib/format";

function fileExt(name: string): string {
  return name.split(".").pop()?.toLowerCase() || "";
}

function TypeIcon({ name }: { name: string }) {
  const ext = fileExt(name);
  if (ext === "pdf")
    return <FileText className="h-5 w-5 text-red-600 dark:text-red-400" />;
  if (["docx", "doc", "docm", "odt", "rtf"].includes(ext))
    return <FileText className="h-5 w-5 text-blue-600 dark:text-blue-400" />;
  if (["xlsx", "xls", "xlsm", "ods"].includes(ext))
    return (
      <FileSpreadsheet className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
    );
  if (["pptx", "ppt", "pptm", "odp"].includes(ext))
    return (
      <Presentation className="h-5 w-5 text-amber-600 dark:text-amber-400" />
    );
  if (["csv", "tsv"].includes(ext))
    return <Table className="h-5 w-5 text-violet-600 dark:text-violet-400" />;
  return <FileText className="h-5 w-5 text-muted-foreground" />;
}

type KnowledgeAction = "reindex" | "remove" | null;

const sectionLabelClass = "mb-2.5 text-xs font-medium text-muted-foreground";

/** Longer documents get a field for the page instead of a button for each. */
const MAX_PAGE_BUTTONS = 12;

function PageField({
  page,
  count,
  onChange,
}: {
  page: number;
  count: number;
  onChange: (page: number) => void;
}) {
  const t = useT();
  const [value, setValue] = useState(String(page));
  useEffect(() => setValue(String(page)), [page]);
  const go = () => {
    const wanted = Number.parseInt(value, 10);
    if (Number.isNaN(wanted)) setValue(String(page));
    else {
      const next = Math.min(count, Math.max(1, wanted));
      setValue(String(next));
      if (next !== page) onChange(next);
    }
  };
  return (
    <label className="mt-2.5 flex items-center justify-center gap-2 text-xs text-muted-foreground">
      {t("workspace.documents.goToPage")}
      <input
        inputMode="numeric"
        value={value}
        onChange={(e) => setValue(e.target.value.replace(/\D/g, ""))}
        onFocus={(e) => e.target.select()}
        onBlur={go}
        onKeyDown={(e) => {
          if (e.key === "Enter") go();
        }}
        className={cn(
          fieldClass,
          "h-7 w-16 px-2 text-center text-xs tabular-nums",
        )}
      />
    </label>
  );
}

export function DocumentDetailModal({
  doc,
  onClose,
  onChanged,
  onDeleted,
  initialPage = 1,
}: {
  doc: DocumentDTO;
  onClose: () => void;
  /** Called with the updated doc (or null to trigger a list refresh). */
  onChanged: (doc: DocumentDTO | null) => void;
  onDeleted: (id: string) => void;
  initialPage?: number;
}) {
  useT();
  const rightToLeft = useDirection() === "rtl";
  // ── Preview state ─────────────────────────────────────────────────
  const [pages, setPages] = useState<{
    count: number;
    source_mtime: number | null;
  } | null>(null);
  const [pagesError, setPagesError] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState(
    Number.isSafeInteger(initialPage) && initialPage > 0 ? initialPage : 1,
  );
  const [artifact, setArtifact] = useState<ArtifactDetail>();
  const [artifactLoading, setArtifactLoading] = useState(false);
  const [artifactError, setArtifactError] = useState(false);
  const [reindexFailed, setReindexFailed] = useState(false);
  const loadArtifact = async () => {
    setArtifactLoading(true);
    setArtifactError(false);
    try {
      setArtifact(await artifactsApi.detail(doc.id, 1));
    } catch {
      setArtifactError(true);
    } finally {
      setArtifactLoading(false);
    }
  };

  // ── Knowledge state ───────────────────────────────────────────────
  const [action, setAction] = useState<KnowledgeAction>(null);
  const [progress, setProgress] = useState<DigestProgress | null>(null);

  // ── Collections state ─────────────────────────────────────────────
  const [collections, setCollections] = useState<string[]>(
    doc.collections ?? [],
  );
  const [newCollection, setNewCollection] = useState("");
  const [collectionsBusy, setCollectionsBusy] = useState(false);

  // ── Rename state ──────────────────────────────────────────────────
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState(doc.filename);
  const renameInputRef = useRef<HTMLInputElement>(null);

  // ── Deletion state ────────────────────────────────────────────────
  const [deleting, setDeleting] = useState(false);
  const [changeError, setChangeError] = useState("");

  // Fetch the pages manifest when the modal opens (or after reindex)
  const loadPreview = useCallback(async () => {
    setPagesError(null);
    const manifest = await getDocumentPages(doc.id);
    if (manifest) {
      setPages({ count: manifest.count, source_mtime: manifest.source_mtime });
      setCurrentPage((p) => Math.max(1, Math.min(p, manifest.count)));
    } else {
      setPagesError(t("workspace.documents.previewUnavailable"));
      setPages(null);
    }
  }, [doc.id]);

  useEffect(() => {
    loadPreview();
  }, [loadPreview]);

  useEffect(() => {
    if (renaming) renameInputRef.current?.focus();
  }, [renaming]);

  // Keyboard: left/right arrows navigate pages
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (
        e.defaultPrevented ||
        (e.target instanceof Element && e.target.closest('[role="menu"]'))
      )
        return;
      if (pages && e.key === (rightToLeft ? "ArrowRight" : "ArrowLeft"))
        setCurrentPage((p) => Math.max(1, p - 1));
      if (pages && e.key === (rightToLeft ? "ArrowLeft" : "ArrowRight"))
        setCurrentPage((p) => Math.min(pages.count, p + 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pages, rightToLeft]);

  // ── Knowledge actions ─────────────────────────────────────────────
  const handleReindex = async () => {
    setAction("reindex");
    setReindexFailed(false);
    setProgress(null);
    await reindexDocumentStream(doc.id, {
      onProgress: (p) => setProgress(p),
      onDone: (updated) => {
        setAction(null);
        setProgress(null);
        onChanged(updated);
        // The preview stays valid (file unchanged), but refresh anyway to
        // pick up any count changes from re-rendered page images.
        loadPreview();
      },
      onError: () => {
        setAction(null);
        setProgress(null);
        setReindexFailed(true);
        // Show the current status; the window stays open for the message.
        void getDocument(doc.id).then(onChanged);
      },
    });
  };

  const handleRemoveKnowledge = async () => {
    if (
      !(await confirmDialog(
        t("workspace.documents.removeKnowledgeConfirm", {
          filename: doc.filename,
        }),
      ))
    )
      return;
    setAction("remove");
    setChangeError("");
    const updated = await removeDocumentKnowledge(doc.id);
    setAction(null);
    if (updated) onChanged(updated);
    else setChangeError(t("errors.unexpected"));
  };

  // ── Collections handlers ──────────────────────────────────────────
  const persistCollections = async (next: string[]) => {
    setCollections(next);
    setCollectionsBusy(true);
    setChangeError("");
    try {
      onChanged(await updateDocument(doc.id, { collections: next }));
    } catch (reason) {
      setCollections(collections);
      setChangeError(errorText(reason));
    } finally {
      setCollectionsBusy(false);
    }
  };

  const addCollection = () => {
    const value = newCollection.trim();
    if (!value) return;
    if (collections.some((c) => c.toLowerCase() === value.toLowerCase())) {
      setNewCollection("");
      return;
    }
    setNewCollection("");
    persistCollections([...collections, value]);
  };

  const removeCollection = (name: string) => {
    persistCollections(collections.filter((c) => c !== name));
  };

  // ── Rename / delete ───────────────────────────────────────────────
  const confirmRename = async () => {
    const newName = renameValue.trim();
    setRenaming(false);
    if (!newName || newName === doc.filename) return;
    setChangeError("");
    try {
      onChanged(await updateDocument(doc.id, { filename: newName }));
    } catch (reason) {
      setChangeError(errorText(reason));
    }
  };

  const handleDownload = async () => {
    setChangeError("");
    try {
      await downloadDocument(doc);
    } catch (reason) {
      setChangeError(errorText(reason));
    }
  };

  const handleDelete = async () => {
    if (
      !(await confirmDialog(
        t("workspace.documents.deleteConfirm", { filename: doc.filename }),
      ))
    )
      return;
    setDeleting(true);
    setChangeError("");
    try {
      await deleteDocument(doc.id);
      onDeleted(doc.id);
    } catch (reason) {
      setChangeError(errorText(reason));
    } finally {
      setDeleting(false);
    }
  };

  // ── Derived knowledge UI state ────────────────────────────────────
  const isReady = doc.digestion_status === "ready";
  const isDigesting =
    doc.digestion_status === "digesting" || action === "reindex";
  const isFailed = doc.digestion_status === "failed";

  const totalPages = pages?.count ?? doc.total_pages ?? 0;

  return (
    <Modal
      label={doc.filename}
      onClose={onClose}
      onEscapeKeyDown={(event) => {
        // Escape first leaves the name as it was.
        if (renaming) event.preventDefault();
      }}
      className="max-h-[88vh] max-w-3xl"
    >
      {/* Header */}
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border/60 px-5">
        <TypeIcon name={doc.filename} />
        {renaming ? (
          <input
            ref={renameInputRef}
            value={renameValue}
            onChange={(e) => setRenameValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") confirmRename();
              if (e.key === "Escape") {
                // Leave the name as it was and keep the window open.
                e.preventDefault();
                setRenaming(false);
              }
            }}
            onBlur={confirmRename}
            className="h-8 min-w-0 flex-1 rounded-lg border border-primary/50 bg-transparent px-2.5 text-[15px] font-semibold text-foreground outline-none"
          />
        ) : (
          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <h2
              dir="auto"
              className="align-interface truncate text-[15px] font-semibold text-foreground"
              title={doc.original_filename}
            >
              {doc.filename}
            </h2>
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => {
                setRenameValue(doc.filename);
                setRenaming(true);
              }}
              aria-label={t("workspace.documents.rename")}
              title={t("workspace.documents.rename")}
              className="shrink-0"
            >
              <Pencil />
            </Button>
          </div>
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={onClose}
          aria-label={t("common.close")}
        >
          <X />
        </Button>
      </div>

      {changeError && (
        <p
          role="alert"
          className="shrink-0 border-b border-danger/25 bg-danger/5 px-5 py-2.5 text-[12.5px] text-danger"
        >
          {changeError}
        </p>
      )}

      {/* Body */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="grid md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          {/* ── Preview column ─────────────────────────────────── */}
          <div className="border-b border-border/60 p-5 md:border-b-0 md:border-e">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <p className={cn(sectionLabelClass, "mb-0")}>
                {t("workspace.documents.preview")}
              </p>
              {artifact ? (
                <ArtifactChatMenu
                  artifact={artifact}
                  defaultOpen
                  section={
                    pages && ["pdf", "pptx"].includes(fileExt(doc.filename))
                      ? artifact.outline.sections.find(
                          (part) =>
                            part.page === currentPage ||
                            part.slide === currentPage,
                        )
                      : undefined
                  }
                  beforeChoose={() => {
                    onClose();
                    return true;
                  }}
                />
              ) : (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={artifactLoading}
                  onClick={() => void loadArtifact()}
                >
                  {artifactLoading && (
                    <Loader2 className="size-4 animate-spin" />
                  )}
                  {t("artifacts.useInChat")}
                </Button>
              )}
            </div>
            {artifactError && (
              <p role="alert" className="mt-2 text-xs text-danger">
                {t("artifacts.useInChatUnavailable")}
              </p>
            )}

            {pages ? (
              <div>
                <div className="relative flex items-center justify-center overflow-hidden rounded-lg border border-border/60 bg-secondary/40">
                  <img
                    src={documentPageUrl(
                      doc.id,
                      currentPage,
                      "full",
                      pages.source_mtime,
                    )}
                    alt={t("workspace.documents.pageAlt", {
                      page: currentPage,
                      filename: doc.filename,
                    })}
                    className="max-h-80 w-auto object-contain"
                  />
                  {pages.count > 1 && (
                    <>
                      <button
                        onClick={() =>
                          setCurrentPage((p) => Math.max(1, p - 1))
                        }
                        disabled={currentPage <= 1}
                        className="absolute start-2 flex h-8 w-8 items-center justify-center rounded-full bg-background/80 text-foreground backdrop-blur-sm transition-colors hover:bg-background disabled:opacity-30"
                        title={t("workspace.documents.previousPage")}
                      >
                        <ChevronLeft className="rtl:rotate-180 h-4 w-4" />
                      </button>
                      <button
                        onClick={() =>
                          setCurrentPage((p) => Math.min(pages.count, p + 1))
                        }
                        disabled={currentPage >= pages.count}
                        className="absolute end-2 flex h-8 w-8 items-center justify-center rounded-full bg-background/80 text-foreground backdrop-blur-sm transition-colors hover:bg-background disabled:opacity-30"
                        title={t("workspace.documents.nextPage")}
                      >
                        <ChevronRight className="rtl:rotate-180 h-4 w-4" />
                      </button>
                    </>
                  )}
                </div>
                {pages.count > MAX_PAGE_BUTTONS && (
                  <PageField
                    page={currentPage}
                    count={pages.count}
                    onChange={setCurrentPage}
                  />
                )}
                {pages.count > 1 && pages.count <= MAX_PAGE_BUTTONS && (
                  <div className="mt-2.5 flex flex-wrap items-center justify-center gap-1.5">
                    {Array.from({ length: pages.count }, (_, i) => i + 1).map(
                      (n) => (
                        <button
                          key={n}
                          onClick={() => setCurrentPage(n)}
                          className={cn(
                            "h-6 w-6 rounded-md text-[11px] font-medium transition-colors",
                            n === currentPage
                              ? "bg-primary/15 text-primary"
                              : "text-muted-foreground hover:bg-secondary hover:text-foreground",
                          )}
                        >
                          {n}
                        </button>
                      ),
                    )}
                  </div>
                )}
                <p className="mt-2 text-center text-[11px] text-muted-foreground">
                  {t("workspace.documents.pageCount", {
                    current: currentPage,
                    total: pages.count,
                  })}
                </p>
              </div>
            ) : pagesError ? (
              <div className="flex h-48 flex-col items-center justify-center rounded-lg border border-dashed border-border/60 bg-secondary/30 px-4 text-center">
                <BookOpen className="mb-2 h-7 w-7 text-muted-foreground" />
                <p className="text-[12.5px] text-muted-foreground">
                  {pagesError}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  {t("workspace.documents.useDownload")}
                </p>
              </div>
            ) : (
              <div className="flex h-48 flex-col items-center justify-center rounded-lg border border-dashed border-border/60 bg-secondary/30">
                <Loader2 className="mb-2 h-5 w-5 animate-spin text-primary/60" />
                <p className="text-[12.5px] text-muted-foreground">
                  {t("workspace.documents.renderingPreview")}
                </p>
              </div>
            )}
          </div>

          {/* ── Info column ────────────────────────────────────── */}
          <div className="space-y-6 p-5">
            {/* Information */}
            <section>
              <p className={sectionLabelClass}>
                {t("workspace.documents.information")}
              </p>
              <dl className="space-y-2 text-[13px]">
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">
                    {t("workspace.documents.infoType")}
                  </dt>
                  <dd className="font-medium uppercase text-foreground">
                    {fileExt(doc.filename) || "—"}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">
                    {t("workspace.documents.infoSize")}
                  </dt>
                  <dd className="font-medium text-foreground">
                    {formatBytes(doc.file_size_bytes)}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">
                    {t("workspace.documents.infoAdded")}
                  </dt>
                  <dd className="font-medium text-foreground">
                    {formatDate(doc.created_at)}
                  </dd>
                </div>
                {doc.updated_at && doc.updated_at !== doc.created_at && (
                  <div className="flex justify-between gap-3">
                    <dt className="text-muted-foreground">
                      {t("workspace.documents.infoUpdated")}
                    </dt>
                    <dd className="font-medium text-foreground">
                      {formatDate(doc.updated_at)}
                    </dd>
                  </div>
                )}
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">
                    {t("workspace.documents.scope")}
                  </dt>
                  <dd className="font-medium capitalize text-foreground">
                    {t(`workspace.documents.${doc.scope}`)}
                  </dd>
                </div>
                {totalPages > 0 && (
                  <div className="flex justify-between gap-3">
                    <dt className="text-muted-foreground">
                      {t("workspace.documents.pages")}
                    </dt>
                    <dd className="font-medium text-foreground">
                      {totalPages}
                    </dd>
                  </div>
                )}
              </dl>
            </section>

            {/* AI Knowledge */}
            <section>
              <p className={sectionLabelClass}>
                {t("workspace.documents.aiKnowledge")}
              </p>

              {isDigesting ? (
                <div className="rounded-lg border border-primary/25 bg-primary/5 px-3.5 py-3">
                  <div className="flex items-center gap-2 text-[13px] font-medium text-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                    {progress
                      ? digestText(progress)
                      : t("workspace.documents.digesting")}
                    {progress && (
                      <span className="ms-auto text-xs text-muted-foreground">
                        {progress.percent}%
                      </span>
                    )}
                  </div>
                  {progress && (
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-secondary">
                      <div
                        className="h-full rounded-full bg-primary transition-all"
                        style={{ width: `${progress.percent}%` }}
                      />
                    </div>
                  )}
                </div>
              ) : isReady && !isSearchable(doc) ? (
                <div className="space-y-2.5 rounded-lg border border-warning/25 bg-warning/5 px-3.5 py-3">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium text-warning">
                    <AlertCircle className="h-4 w-4" />{" "}
                    {t("workspace.documents.notSearchable")}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {t("workspace.documents.notSearchableDescription")}
                  </p>
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={handleReindex}
                    disabled={action !== null}
                  >
                    <RefreshCw />
                    {t("workspace.documents.reindex")}
                  </Button>
                </div>
              ) : isReady ? (
                <div className="space-y-2.5 rounded-lg border border-success/25 bg-success/5 px-3.5 py-3">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium text-success">
                    <Check className="h-4 w-4" />{" "}
                    {t("workspace.documents.indexed")}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {t(
                      doc.total_chunks === 1
                        ? "workspace.documents.chunkCount_one"
                        : "workspace.documents.chunkCount",
                      { count: doc.total_chunks },
                    )}
                    {doc.total_images > 0
                      ? ` · ${t(doc.total_images === 1 ? "workspace.documents.imageCount_one" : "workspace.documents.imageCount", { count: doc.total_images })}`
                      : ""}{" "}
                    ·{" "}
                    {doc.scope === "public"
                      ? t("workspace.documents.searchableAll")
                      : t("workspace.documents.searchableOne")}
                  </p>
                  {reindexFailed && (
                    <p role="alert" className="text-xs text-danger">
                      {t("workspace.documents.reindexKept")}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2 pt-0.5">
                    <Button
                      variant="outline"
                      size="xs"
                      onClick={handleReindex}
                      disabled={action !== null}
                    >
                      <RefreshCw />
                      {t("workspace.documents.reindex")}
                    </Button>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={handleRemoveKnowledge}
                      disabled={action !== null}
                      className="text-danger hover:bg-danger/10 hover:text-danger"
                    >
                      <X />
                      {t("workspace.documents.removeKnowledge")}
                    </Button>
                  </div>
                </div>
              ) : isFailed ? (
                <div className="space-y-2.5 rounded-lg border border-danger/25 bg-danger/5 px-3.5 py-3">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium text-danger">
                    <AlertCircle className="h-4 w-4" />{" "}
                    {t("workspace.documents.indexFailed")}
                  </div>
                  {doc.digestion_error && (
                    <p
                      dir="auto"
                      className="align-interface line-clamp-3 text-xs text-muted-foreground"
                      title={errorText(doc.digestion_error)}
                    >
                      {errorText(doc.digestion_error)}
                    </p>
                  )}
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={handleReindex}
                    disabled={action !== null}
                  >
                    <RefreshCw />
                    {t("workspace.documents.retryIndex")}
                  </Button>
                </div>
              ) : (
                <div className="space-y-2.5 rounded-lg border border-border/60 bg-secondary/40 px-3.5 py-3">
                  <div className="flex items-center gap-1.5 text-[13px] font-medium text-foreground">
                    <Brain className="h-4 w-4 text-muted-foreground" />{" "}
                    {t("workspace.documents.notIndexed")}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {t("workspace.documents.notIndexedDescription")}
                  </p>
                  <Button
                    size="xs"
                    onClick={handleReindex}
                    disabled={action !== null}
                  >
                    <Brain />
                    {t("workspace.documents.indexForRag")}
                  </Button>
                </div>
              )}
            </section>

            {/* Collections */}
            <section>
              <p className={sectionLabelClass}>
                {t("workspace.documents.collections")}
              </p>
              <div className="flex flex-wrap items-center gap-1.5">
                {collections.length === 0 && !collectionsBusy && (
                  <p className="text-xs text-muted-foreground">
                    {t("workspace.documents.noCollections")}
                  </p>
                )}
                {collections.map((name) => (
                  <span
                    key={name}
                    className="inline-flex items-center gap-1 rounded-full bg-primary/10 py-1 ps-2.5 pe-1 text-[11.5px] font-medium text-primary ring-1 ring-primary/20"
                  >
                    {name}
                    <button
                      onClick={() => removeCollection(name)}
                      disabled={collectionsBusy}
                      className="flex h-4 w-4 items-center justify-center rounded-full transition-colors hover:bg-primary/20"
                      title={t("workspace.documents.removeCollection", {
                        name,
                      })}
                    >
                      <X className="h-2.5 w-2.5" />
                    </button>
                  </span>
                ))}
                {collectionsBusy && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
                )}
              </div>
              <div className="mt-2 flex items-center gap-1.5">
                <input
                  value={newCollection}
                  onChange={(e) => setNewCollection(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") addCollection();
                  }}
                  placeholder={t("workspace.documents.addCollection")}
                  className={cn(fieldClass, "h-9 min-w-0 flex-1")}
                />
                <Button
                  variant="outline"
                  size="icon-sm"
                  onClick={addCollection}
                  disabled={!newCollection.trim() || collectionsBusy}
                  title={t("workspace.documents.addCollection")}
                  aria-label={t("workspace.documents.addCollection")}
                >
                  <Plus />
                </Button>
              </div>
            </section>
          </div>
        </div>
      </div>

      {/* Footer */}
      <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-t border-border/60 px-5">
        <Button
          variant="ghost"
          size="sm"
          onClick={handleDelete}
          disabled={deleting || action !== null}
          className="text-danger hover:bg-danger/10 hover:text-danger"
        >
          {deleting ? <Loader2 className="animate-spin" /> : <Trash2 />}
          {t("workspace.common.delete")}
        </Button>
        <Button size="sm" onClick={() => void handleDownload()}>
          <Download />
          {t("images.download")}
        </Button>
      </div>
    </Modal>
  );
}

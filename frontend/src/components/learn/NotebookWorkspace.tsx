import { SearchField } from "@/components/ui/Toolbar";
import { forgetLearnLists } from "@/lib/learnLists";
import { Select } from "@/components/ui/select";
import { digestText } from "@/lib/digestProgress";
import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  CircleHelp,
  ArrowLeft,
  Plus,
  Upload,
  FileText,
  BookOpen,
  Layers,
  Loader2,
  X,
  ExternalLink,
  Pencil,
  Trash2,
} from "lucide-react";
import {
  notebooksApi,
  notebookSourceCount,
  type NotebookKind,
  type NotebookItem,
} from "@/api/notebooksClient";
import { listDocuments, uploadDocumentStream } from "@/api/documentsClient";
import { DropHint } from "@/components/ui/DropHint";
import { DOCUMENT_TYPES, sortDocuments } from "@/lib/attachFiles";
import { uploadDocuments } from "@/lib/uploadDocuments";
import { useFileDrop } from "@/lib/useFileDrop";
import { artifactsApi } from "@/api/artifactsClient";
import { notesApi } from "@/api/notesClient";
import { flashcardsApi } from "@/api/flashcardsClient";
import { quizzesApi } from "@/api/quizzesClient";
import { QuizSession } from "./QuizSession";
import { useNotebookStore } from "@/store/notebookStore";
import { useChatStore } from "@/store/chatStore";
import { useT } from "@/store/settingsStore";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { fieldClass, ConfirmDelete } from "./LearnDialogs";
import { CardMarkdown } from "./CardMarkdown";
import { StudySession } from "./StudySession";
import { MobileMenuButton } from "@/components/layout/Sidebar";
import { NotebookSourcePreview } from "./NotebookSourcePreview";
import { CitationPreview, CitationPreviewDialog } from "./CitationPreview";
import type { SourceLocation } from "@/lib/sourceNavigation";
import { SourceAction } from "./SourceAction";

const kinds: NotebookKind[] = ["document", "artifact", "note", "deck", "quiz"];

function itemUrl(item: NotebookItem) {
  if (item.kind === "quiz") return `/learn/quizzes/${item.target_id}`;
  return item.kind === "note"
    ? `/learn/notes/${item.target_id}`
    : item.kind === "deck"
      ? `/learn/flashcards/${item.target_id}`
      : item.kind === "document"
        ? `/workspace/documents?document=${item.target_id}`
        : `/workspace/artifacts/${item.target_id}`;
}

export function NotebookWorkspace({ id }: { id: string }) {
  const t = useT();
  const navigate = useNavigate();
  const saved = useNotebookStore((s) => s.notebook);
  const notebook = saved?.id === id ? saved : null;
  const mobileTab = useNotebookStore((s) => s.mobileTab);
  const streaming = useChatStore(
    (s) =>
      s.conversations
        .find((c) => c.id === notebook?.conversation_id)
        ?.messages.some((m) => m.isStreaming) ?? false,
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [picker, setPicker] = useState(false);
  const [kind, setKind] = useState<NotebookKind>("document");
  const [candidates, setCandidates] = useState<{ id: string; title: string }[]>(
    [],
  );
  const [search, setSearch] = useState("");
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [progress, setProgress] = useState("");
  const [preview, setPreview] = useState<{
    item: NotebookItem;
    content: string;
    source?: SourceLocation;
  } | null>(null);
  const [study, setStudy] = useState<string | null>(null);
  const [quiz, setQuiz] = useState<string | null>(null);
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (
        event as CustomEvent<{ notebookId: string; quizId: string }>
      ).detail;
      if (detail?.notebookId === id && detail.quizId) setQuiz(detail.quizId);
    };
    window.addEventListener("notebook-quiz", listener);
    return () => window.removeEventListener("notebook-quiz", listener);
  }, [id]);
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (
        event as CustomEvent<{ notebookId: string; deckId: string }>
      ).detail;
      if (detail?.notebookId === id && detail.deckId) setStudy(detail.deckId);
    };
    window.addEventListener("notebook-study", listener);
    return () => window.removeEventListener("notebook-study", listener);
  }, [id]);
  const [sourcePreview, setSourcePreview] = useState<NotebookItem | null>(null);
  const [citation, setCitation] = useState<SourceLocation | null>(null);
  useEffect(() => {
    setCitation(null);
    const listener = (event: Event) => {
      const detail = (
        event as CustomEvent<{ notebookId: string; source: SourceLocation }>
      ).detail;
      if (
        detail?.notebookId === id &&
        (detail.source?.documentId || detail.source?.artifact)
      ) {
        setCitation(detail.source);
      }
    };
    window.addEventListener("notebook-source", listener);
    return () => window.removeEventListener("notebook-source", listener);
  }, [id]);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [newNote, setNewNote] = useState(false);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteContent, setNoteContent] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const currentId = useRef(id);
  currentId.current = id;
  const refresh = useCallback(async () => {
    const value = await notebooksApi.get(id);
    if (currentId.current === id)
      useNotebookStore.getState().setNotebook(value);
  }, [id]);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    notebooksApi
      .get(id, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted)
          useNotebookStore.getState().setNotebook(value);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [id]);
  useEffect(() => {
    if (!streaming) refresh().catch((e) => setError(errorText(e)));
  }, [streaming, refresh]);
  useEffect(() => {
    if (!picker) return;
    let cancelled = false;
    setLoadingCandidates(true);
    const load = async () => {
      if (kind === "quiz")
        return (await quizzesApi.listAll()).map((q) => ({
          id: q.id,
          title: q.title,
        }));
      if (kind === "document")
        return (await listDocuments()).map((d) => ({
          id: d.id,
          title: d.filename,
        }));
      if (kind === "note")
        return (await notesApi.list()).map((n) => ({
          id: n.id,
          title: n.title,
        }));
      if (kind === "deck")
        return (await flashcardsApi.list()).map((d) => ({
          id: d.id,
          title: d.title,
        }));
      const values = [];
      let offset: number | null = 0;
      while (offset !== null && !cancelled) {
        const result = await artifactsApi.list(offset);
        values.push(
          ...result.items
            .filter((a) => a.kind !== "upload")
            .map((a) => ({ id: a.id, title: a.title })),
        );
        offset = result.next_offset;
      }
      return values;
    };
    load()
      .then((values) => {
        if (!cancelled) setCandidates(values);
      })
      .catch((e) => {
        if (!cancelled) setError(errorText(e));
      })
      .finally(() => {
        if (!cancelled) setLoadingCandidates(false);
      });
    return () => {
      cancelled = true;
    };
  }, [picker, kind]);
  const perform = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const uploadFiles = async (files: File[]) => {
    if (!notebook || !files.length) return;
    const { documents, refused } = sortDocuments(files);
    const problems = refused.length
      ? [t("documents.filesRefused", { files: refused.join(", ") })]
      : [];
    setBusy(true);
    setError("");
    let name = "";
    const failed = await uploadDocuments(documents, {
      upload: uploadDocumentStream,
      scope: "private",
      conversationId: notebook.conversation_id,
      onStart: (file) => {
        name = file.name;
      },
      onProgress: (p) =>
        setProgress(`${name} · ${p.percent}% · ${digestText(p)}`),
      onAdded: async (doc) => {
        await notebooksApi.attach(id, "document", doc.id);
        await refresh();
      },
    });
    for (const { file, message } of failed)
      problems.push(`${file.name}: ${message}`);
    setProgress("");
    setError(problems.join("\n"));
    setBusy(false);
  };
  const rootRef = useRef<HTMLDivElement>(null);
  const isDropping = useFileDrop(
    rootRef,
    !!notebook && !busy && !streaming,
    (files) => void uploadFiles(files),
  );
  if (!notebook)
    return (
      <div className="absolute inset-0 z-40 flex items-center justify-center bg-background">
        {error ? (
          <div className="text-center">
            <p role="alert">{error}</p>
            <Link className="text-primary" to="/learn/notebooks">
              {t("notebooks.back")}
            </Link>
          </div>
        ) : (
          <Loader2 className="size-6 animate-spin" />
        )}
      </div>
    );
  const sources = notebook.items.filter(
    (i) => i.kind === "document" || i.kind === "artifact",
  );
  const materials = notebook.items.filter(
    (i) => i.kind === "note" || i.kind === "deck" || i.kind === "quiz",
  );
  const prompt = (action: "notes" | "flashcards" | "quiz") => {
    useNotebookStore.getState().setMobileTab("chat");
    requestAnimationFrame(() =>
      window.dispatchEvent(
        new CustomEvent("notebook-prompt", {
          detail: {
            conversationId: notebook.conversation_id,
            prompt: t(
              action === "quiz"
                ? "quiz.notebookPrompt"
                : action === "notes"
                  ? "notebooks.notesPrompt"
                  : "notebooks.cardsPrompt",
            ),
          },
        }),
      ),
    );
  };
  return (
    <div ref={rootRef} className="absolute inset-0 z-30 pointer-events-none">
      {isDropping && <DropHint className="fixed inset-4 z-100" />}
      <header className="pointer-events-auto absolute inset-x-0 top-0 flex h-14 items-center gap-2 border-b border-border/70 bg-background px-3">
        <MobileMenuButton />
        <Button asChild variant="ghost" size="icon">
          <Link to="/learn/notebooks" aria-label={t("notebooks.back")}>
            <ArrowLeft className="rtl:rotate-180" />
          </Link>
        </Button>
        <BookOpen className="size-4 shrink-0 text-muted-foreground" />
        <h1
          dir="auto"
          className="align-interface min-w-0 flex-1 truncate text-[15px] font-medium"
        >
          {notebook.title}
        </h1>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("notebooks.edit")}
          onClick={() => {
            setTitle(notebook.title);
            setDescription(notebook.description);
            setEditing(true);
          }}
        >
          <Pencil />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          disabled={streaming || busy}
          aria-label={t("notebooks.delete")}
          onClick={() => setDeleting(true)}
        >
          <Trash2 />
        </Button>
      </header>
      <nav className="pointer-events-auto absolute top-14 inset-x-0 h-10 flex xl:hidden bg-background border-b border-border">
        {(["sources", "chat", "studio"] as const).map((tab) => (
          <button
            key={tab}
            type="button"
            aria-current={mobileTab === tab ? "page" : undefined}
            className={`flex-1 border-b-2 text-[13.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60 ${mobileTab === tab ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}
            onClick={() => useNotebookStore.getState().setMobileTab(tab)}
          >
            {t(`notebooks.${tab}`)}
          </button>
        ))}
      </nav>
      <aside
        className={`pointer-events-auto absolute bottom-0 top-24 xl:top-14 start-0 w-full xl:w-64 border-e border-border/70 bg-card overflow-y-auto p-4 [scrollbar-gutter:stable] ${mobileTab === "sources" ? "block" : "hidden xl:block"}`}
      >
        <div className="mb-4 flex h-8 items-center justify-between">
          <h2 className="text-[13.5px] font-medium">
            {t("notebooks.sources")}
          </h2>
          <span dir="ltr" className="text-xs text-muted-foreground">
            {notebookSourceCount(notebook.items)} / {sources.length}
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2 mb-4">
          <Button
            variant="outline"
            size="sm"
            disabled={busy || streaming}
            onClick={() => {
              setKind("document");
              setPicker(true);
            }}
          >
            <Plus className="size-4" />
            {t("notebooks.add")}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={busy || streaming}
            onClick={() => fileInput.current?.click()}
          >
            <Upload className="size-4" />
            {t("notebooks.upload")}
          </Button>
        </div>
        <input
          ref={fileInput}
          type="file"
          className="hidden"
          accept={DOCUMENT_TYPES}
          multiple
          onChange={(e) => {
            void uploadFiles(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        {progress && (
          <p role="status" className="text-xs text-muted-foreground mb-4">
            {progress}
          </p>
        )}
        <p className="text-xs text-muted-foreground mb-4">
          {t("notebooks.sourceHint")}
        </p>
        {sources.length === 0 && (
          <div className="rounded-xl border border-dashed border-border p-5 text-center">
            <FileText className="size-6 mx-auto text-muted-foreground mb-3" />
            <p className="text-sm text-muted-foreground">
              {t("notebooks.noSources")}
            </p>
          </div>
        )}
        <div className="-mx-2 space-y-0.5">
          {sources.map((source) => (
            <div
              key={source.id}
              className="group flex min-h-9 items-center gap-2.5 rounded-lg px-2 py-1.5 transition-colors hover:bg-surface-hover"
            >
              <input
                type="checkbox"
                aria-label={t("notebooks.selectSource", {
                  title: source.title,
                })}
                checked={source.selected}
                disabled={busy || streaming}
                onChange={(e) =>
                  perform(async () => {
                    await notebooksApi.select(id, source.id, e.target.checked);
                  })
                }
              />
              <div className="min-w-0 flex-1">
                <button
                  onClick={() => setSourcePreview(source)}
                  title={source.title}
                  dir="auto"
                  className="align-interface block w-full truncate rounded text-[13px] hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                >
                  {source.title}
                </button>
                {source.status && source.status !== "ready" && (
                  <p className="text-xs text-muted-foreground mt-1">
                    {t(
                      source.status === "failed"
                        ? "notebooks.sourceFailed"
                        : "workspace.documents.digesting",
                    )}
                  </p>
                )}
              </div>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={t("notebooks.removeItem")}
                disabled={busy || streaming}
                className="shrink-0 text-muted-foreground hover:text-danger"
                onClick={() =>
                  perform(() => notebooksApi.unlink(id, source.id))
                }
              >
                <X />
              </Button>
            </div>
          ))}
        </div>
      </aside>
      <aside
        className={`pointer-events-auto absolute bottom-0 top-24 xl:top-14 end-0 w-full xl:w-72 border-s border-border/70 bg-card overflow-y-auto p-4 [scrollbar-gutter:stable] ${mobileTab === "studio" ? "block" : "hidden xl:block"}`}
      >
        <div className="mb-4 flex h-8 items-center justify-between">
          <h2 className="text-[13.5px] font-medium">{t("notebooks.studio")}</h2>
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("notebooks.linkMaterials")}
            disabled={busy || streaming}
            onClick={() => {
              setKind("note");
              setPicker(true);
            }}
          >
            <Plus />
          </Button>
        </div>
        <div className="mb-2 space-y-2">
          {(
            [
              ["notes", FileText, "notebooks.generateNotes"],
              ["flashcards", Layers, "notebooks.generateCards"],
              ["quiz", CircleHelp, "quiz.generate"],
            ] as const
          ).map(([action, Icon, label]) => (
            <Button
              key={action}
              variant="outline"
              className="w-full justify-start"
              disabled={streaming || !notebookSourceCount(notebook.items)}
              onClick={() => prompt(action)}
            >
              <Icon className="text-muted-foreground" />
              {t(label)}
            </Button>
          ))}
        </div>
        <Button
          variant="outline"
          className="mb-5 w-full justify-start"
          disabled={busy || streaming}
          onClick={() => setNewNote(true)}
        >
          <Plus className="size-4" />
          {t("notebooks.newNote")}
        </Button>
        {materials.length === 0 && (
          <p className="text-sm text-muted-foreground py-4">
            {t("notebooks.noMaterials")}
          </p>
        )}
        <div className="space-y-2">
          {materials.map((material) => (
            <div
              key={material.id}
              className="rounded-xl border border-border/70 bg-background p-3 pe-2"
            >
              <div className="flex gap-2 items-center">
                {material.kind === "note" ? (
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                ) : (
                  <Layers className="size-4 shrink-0 text-muted-foreground" />
                )}
                <button
                  dir="auto"
                  className="align-interface min-w-0 flex-1 truncate rounded text-[13px] font-medium hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                  onClick={async () => {
                    if (material.kind === "quiz") {
                      setQuiz(material.target_id);
                      return;
                    }
                    if (material.kind === "deck") {
                      setStudy(material.target_id);
                      return;
                    }
                    try {
                      const note = await notesApi.get(material.target_id);
                      setPreview({
                        item: material,
                        content: note.content,
                        source: {
                          artifact: note.source_artifact,
                          documentId: note.source_document_id,
                          page: note.source_page,
                          chunk: note.source_chunk_id,
                        },
                      });
                    } catch (e) {
                      setError(errorText(e));
                    }
                  }}
                >
                  {material.title}
                </button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t("notebooks.removeItem")}
                  disabled={busy || streaming}
                  className="shrink-0 text-muted-foreground hover:text-danger"
                  onClick={() =>
                    perform(() => notebooksApi.unlink(id, material.id))
                  }
                >
                  <X />
                </Button>
              </div>
              <Link
                className="text-xs text-muted-foreground mt-1 block w-fit ps-6 underline-offset-4 hover:text-foreground hover:underline"
                to={itemUrl(material)}
              >
                {t("notebooks.openLearn")}
              </Link>
            </div>
          ))}
        </div>
      </aside>
      {error && (
        <div className="pointer-events-auto absolute top-24 xl:top-14 start-4 end-4 z-50 bg-card border border-danger/40 text-danger shadow-lg rounded-xl p-3 text-sm flex gap-2">
          <p
            role="alert"
            className="min-w-0 flex-1 break-words whitespace-pre-line"
          >
            {error}
          </p>
          <button aria-label={t("common.close")} onClick={() => setError("")}>
            <X className="size-4" />
          </button>
        </div>
      )}
      {picker && (
        <Dialog open onOpenChange={setPicker}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("notebooks.linkExisting")}</DialogTitle>
            </DialogHeader>
            <Select
              aria-label={t("notebooks.kind")}
              value={kind}
              onValueChange={setKind}
              options={kinds.map((k) => ({
                value: k,
                label: t(`notebooks.kind.${k}`),
              }))}
            />
            <SearchField
              className="mt-3 flex-none"
              label={t("notebooks.search")}
              value={search}
              onChange={setSearch}
            />
            <div className="mt-3 h-72 space-y-0.5 overflow-y-auto">
              {loadingCandidates ? (
                <Loader2 className="size-5 animate-spin" />
              ) : (
                candidates
                  .filter(
                    (c) =>
                      c.title
                        .toLocaleLowerCase()
                        .includes(search.toLocaleLowerCase()) &&
                      !notebook.items.some(
                        (i) => i.kind === kind && i.target_id === c.id,
                      ),
                  )
                  .map((c) => (
                    <button
                      key={c.id}
                      disabled={busy || streaming}
                      className="flex min-h-9 w-full items-center justify-between gap-3 rounded-lg px-3 py-1.5 text-start transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60 disabled:opacity-50"
                      onClick={() =>
                        perform(async () => {
                          await notebooksApi.attach(id, kind, c.id);
                        })
                      }
                    >
                      <span
                        dir="auto"
                        className="align-interface text-sm truncate"
                      >
                        {c.title}
                      </span>
                      <Plus className="size-4 shrink-0" />
                    </button>
                  ))
              )}
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setPicker(false)}>
                {t("common.close")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {citation && !preview && !quiz && !study && (
        <CitationPreview
          key={JSON.stringify(citation)}
          source={citation}
          className="pointer-events-auto absolute bottom-0 top-24 end-0 z-30 h-auto w-full border-s shadow-xl xl:top-14 xl:w-[min(50%,40rem)]"
          onClose={() => setCitation(null)}
        />
      )}
      {sourcePreview && (
        <NotebookSourcePreview
          key={sourcePreview.target_id}
          id={sourcePreview.target_id}
          title={sourcePreview.title}
          onClose={() => setSourcePreview(null)}
        />
      )}
      {preview && (
        <Dialog open onOpenChange={() => setPreview(null)}>
          <DialogContent className="max-w-3xl">
            <DialogHeader>
              <DialogTitle>{preview.item.title}</DialogTitle>
            </DialogHeader>
            <div className="max-h-[65vh] overflow-y-auto">
              <CardMarkdown text={preview.content} />
            </div>
            <DialogFooter>
              {preview.source && <SourceAction {...preview.source} />}
              <Button asChild variant="outline">
                <Link to={itemUrl(preview.item)}>
                  <ExternalLink className="size-4" />
                  {t("notebooks.openLearn")}
                </Link>
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {quiz && (
        <Dialog open onOpenChange={() => setQuiz(null)}>
          <DialogContent className="max-w-3xl h-[85vh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{t("learn.quizzes")}</DialogTitle>
            </DialogHeader>
            <QuizSession quizId={quiz} onClose={() => setQuiz(null)} />
          </DialogContent>
        </Dialog>
      )}
      {study && (
        <Dialog open onOpenChange={() => setStudy(null)}>
          <DialogContent className="max-w-3xl h-[85vh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{t("learn.study")}</DialogTitle>
            </DialogHeader>
            <StudySession deckId={study} onClose={() => setStudy(null)} />
          </DialogContent>
        </Dialog>
      )}
      {citation && (preview || quiz || study) && (
        <CitationPreviewDialog
          key={JSON.stringify(citation)}
          source={citation}
          onClose={() => setCitation(null)}
        />
      )}
      {editing && (
        <Dialog open onOpenChange={setEditing}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("notebooks.edit")}</DialogTitle>
            </DialogHeader>
            <label className="space-y-1 text-sm">
              {t("notebooks.title")}
              <input
                className={fieldClass}
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label className="space-y-1 text-sm">
              {t("learn.description")}
              <textarea
                dir={textDirection(description)}
                className={fieldClass}
                maxLength={2000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>
            <DialogFooter>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setEditing(false)}
              >
                {t("learn.cancel")}
              </Button>
              <Button
                disabled={busy || !title.trim()}
                onClick={() =>
                  perform(async () => {
                    await notebooksApi.update(id, title.trim(), description);
                    setEditing(false);
                  })
                }
              >
                {t("learn.save")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {newNote && (
        <Dialog open onOpenChange={setNewNote}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("notebooks.newNote")}</DialogTitle>
            </DialogHeader>
            <input
              aria-label={t("learn.noteTitle")}
              placeholder={t("notebooks.title")}
              className={fieldClass}
              value={noteTitle}
              maxLength={200}
              onChange={(e) => setNoteTitle(e.target.value)}
            />
            <textarea
              dir={textDirection(noteContent)}
              aria-label={t("learn.noteContent")}
              className={`${fieldClass} font-mono`}
              rows={10}
              maxLength={40000}
              value={noteContent}
              onChange={(e) => setNoteContent(e.target.value)}
            />
            <DialogFooter>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setNewNote(false)}
              >
                {t("learn.cancel")}
              </Button>
              <Button
                disabled={busy || streaming || !noteTitle.trim()}
                onClick={() =>
                  perform(async () => {
                    const note = await notesApi.create(noteTitle.trim());
                    await notesApi.save(
                      note.id,
                      noteTitle.trim(),
                      noteContent,
                      false,
                    );
                    await notebooksApi.attach(id, "note", note.id);
                    setNewNote(false);
                    setNoteTitle("");
                    setNoteContent("");
                  })
                }
              >
                {t("learn.save")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {deleting && (
        <ConfirmDelete
          warning={t("notebooks.deleteWarning")}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            await notebooksApi.delete(id);
            forgetLearnLists();
            useNotebookStore.getState().setNotebook(null);
            navigate("/learn/notebooks");
          }}
        />
      )}
    </div>
  );
}

import { errorText } from "@/lib/errorText";
import { unsavedNotes } from "@/lib/unsavedWork";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { FileText, Pin, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  cardClass,
  EmptyState,
  SegmentedControl,
} from "@/components/ui/primitives";
import {
  forgetLearnLists,
  isFreshLearnList,
  keepLearnList,
  learnList,
} from "@/lib/learnLists";
import { plainExcerpt } from "@/lib/plainExcerpt";
import { cn } from "@/lib/utils";
import {
  CreateButton,
  LearnCard,
  LearnCardsLoading,
  LearnCollection,
  LearnDetailHeader,
  LearnDetailPending,
  LearnGrid,
} from "./LearnFrame";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  notesApi,
  type StudyNote,
  type NoteAction,
  type NoteProposal,
} from "@/api/notesClient";
import { useT } from "@/store/settingsStore";
import { CardMarkdown } from "./CardMarkdown";
import { SourceAction } from "./SourceAction";
import { ConfirmDelete } from "./LearnDialogs";
import { DeckArtifact } from "./DeckArtifact";
import { QuizGenerateDialog } from "./QuizGenerateDialog";
import {
  applyNoteProposal,
  selectedNoteSection,
  type NoteSelection,
} from "@/lib/studyNotes";
import { formatDateTime } from "@/lib/format";

export function NotesList({ recent = false }: { recent?: boolean }) {
  const t = useT();
  const navigate = useNavigate();
  const [notes, setNotes] = useState(() => learnList<StudyNote>("notes"));
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!search && isFreshLearnList("notes")) return;
    const controller = new AbortController();
    // The notes shown stay until the new ones arrive.
    const timer = setTimeout(
      () => {
        notesApi
          .list(search, controller.signal)
          .then((found) => {
            if (!search) keepLearnList("notes", found);
            setNotes(found);
            setError("");
          })
          .catch((e) => {
            if (!controller.signal.aborted) setError(errorText(e));
          });
      },
      search ? 200 : 0,
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [search]);
  const create = async () => {
    setBusy(true);
    try {
      const note = await notesApi.create(t("learn.untitledNote"));
      navigate(`/learn/notes/${note.id}`);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const groups = !notes
    ? []
    : recent
      ? [
          {
            key: "recent",
            notes: [...notes]
              .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
              .slice(0, 4),
          },
        ]
      : [
          { key: "learn.pinned", notes: notes.filter((n) => n.pinned) },
          { key: "learn.notesRecent", notes: notes.filter((n) => !n.pinned) },
        ].filter((group) => group.notes.length);
  return (
    <LearnCollection
      recent={recent}
      title={t(recent ? "learn.recentNotes" : "learn.notes")}
      search={search}
      onSearch={setSearch}
      searchLabel={t("learn.searchNotes")}
      error={error}
      action={
        <CreateButton
          recent={recent}
          label={t("learn.newNote")}
          busy={busy}
          onClick={() => void create()}
        />
      }
    >
      {!notes ? (
        !error && <LearnCardsLoading />
      ) : !notes.length ? (
        <EmptyState
          icon={<FileText />}
          title={t(search ? "learn.noMatchingNotes" : "learn.noNotes")}
        />
      ) : (
        <div className="space-y-6">
          {groups.map((group) => (
            <div key={group.key}>
              {/* Without pinned notes there is nothing to tell apart. */}
              {groups.length > 1 && (
                <p className="mb-3 text-xs text-muted-foreground">
                  {t(group.key)}
                </p>
              )}
              <LearnGrid>
                {group.notes.map((note) => (
                  <LearnCard
                    key={note.id}
                    to={`/learn/notes/${note.id}`}
                    icon={FileText}
                    title={note.title}
                    description={plainExcerpt(note.excerpt ?? "")}
                    meta={formatDateTime(note.updated_at)}
                    badge={
                      note.pinned && (
                        <Pin
                          aria-label={t("learn.pinned")}
                          className="size-3.5 shrink-0 text-muted-foreground"
                        />
                      )
                    }
                  />
                ))}
              </LearnGrid>
            </div>
          ))}
        </div>
      )}
    </LearnCollection>
  );
}

export function NoteDetail({ id }: { id: string }) {
  const t = useT();
  const navigate = useNavigate();
  const [note, setNote] = useState<StudyNote | null>(null);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [selection, setSelection] = useState<NoteSelection | null>(null);
  const [proposal, setProposal] = useState<NoteProposal | null>(null);
  const [proposedSelection, setProposedSelection] =
    useState<typeof selection>(null);
  const [count, setCount] = useState(10);
  const [quizSelection, setQuizSelection] = useState<{ text?: string } | null>(
    null,
  );
  const [deck, setDeck] = useState<{
    id: string;
    title: string;
    card_count: number;
  } | null>(null);
  const inFlight = useRef(false);
  const editorRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    notesApi
      .get(id, controller.signal)
      .then((n) => {
        setNote(n);
        const unsaved = unsavedNotes.get(id);
        setTitle(unsaved?.title ?? n.title);
        setContent(unsaved?.content ?? n.content);
        setPreview(!unsaved && !!n.content);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [id]);
  const dirty = !!note && (title !== note.title || content !== note.content);
  useEffect(() => {
    if (!note) return;
    if (dirty) unsavedNotes.set(id, { title, content });
    else unsavedNotes.delete(id);
  }, [id, note, dirty, title, content]);
  useEffect(() => {
    if (!dirty) return;
    const listener = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  async function run(task: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (e) {
      setError(errorText(e));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  async function save(pinned = note!.pinned) {
    const saved = await notesApi.save(id, title, content, pinned);
    setNote(saved);
    return saved;
  }
  function propose(action: NoteAction) {
    const editor = editorRef.current;
    const scope = editor
      ? selectedNoteSection(
          editor.value,
          editor.selectionStart,
          editor.selectionEnd,
        )
      : null;
    void run(async () => {
      await save();
      const result = await notesApi.propose(id, action, scope?.text, count);
      setProposedSelection(scope);
      setProposal(result);
    });
  }
  const back = () => {
    if (dirty) setLeaving(true);
    else navigate("/learn/notes");
  };
  if (!note)
    return (
      <LearnDetailPending back={t("learn.notes")} onBack={back} error={error} />
    );
  return (
    <>
      <LearnDetailHeader
        back={t("learn.notes")}
        onBack={back}
        title={
          <input
            aria-label={t("learn.noteTitle")}
            dir="auto"
            disabled={busy}
            className="h-8 w-full border-b border-transparent bg-transparent outline-none transition-colors hover:border-border focus:border-primary/50"
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        }
        actions={
          <>
            <Button
              variant="ghost"
              size="icon"
              className="size-8"
              aria-label={t("learn.deleteNote")}
              title={t("learn.deleteNote")}
              disabled={busy}
              onClick={() => setDeleting(true)}
            >
              <Trash2 className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={busy || !title.trim()}
              onClick={() =>
                void run(async () => {
                  await save(!note.pinned);
                })
              }
            >
              <Pin />
              {t(note.pinned ? "learn.unpin" : "learn.pin")}
            </Button>
            <Button
              size="sm"
              disabled={busy || !title.trim() || !dirty}
              onClick={() =>
                void run(async () => {
                  await save();
                })
              }
            >
              {t("learn.save")}
            </Button>
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SegmentedControl
          ariaLabel={t("learn.noteContent")}
          value={preview ? "preview" : "edit"}
          options={[
            { value: "edit", label: t("learn.edit") },
            { value: "preview", label: t("learn.preview") },
          ]}
          onChange={(view) => {
            setPreview(view === "preview");
            if (view === "preview") setSelection(null);
          }}
        />
        <span role="status" className="text-xs text-muted-foreground">
          {t(busy ? "learn.working" : dirty ? "learn.unsaved" : "learn.saved")}
        </span>
        <div className="ms-auto flex flex-wrap items-center gap-3 empty:hidden">
          <SourceAction
            artifact={note.source_artifact}
            documentId={note.source_document_id}
            page={note.source_page}
            chunk={note.source_chunk_id}
          />
          {note.source_conversation_id && (
            <Link
              className="text-xs text-muted-foreground hover:text-primary"
              to={`/${note.source_conversation_id}`}
            >
              {t("learn.viewConversation")}
            </Link>
          )}
        </div>
      </div>
      <div className={cn(cardClass, "min-h-92.5 p-4 sm:p-6")}>
        {preview ? (
          <CardMarkdown text={content || t("learn.emptyNote")} />
        ) : (
          <>
            <label className="sr-only" htmlFor="note-content">
              {t("learn.noteContent")}
            </label>
            <textarea
              ref={editorRef}
              id="note-content"
              dir="auto"
              disabled={busy}
              maxLength={40000}
              className="block w-full min-h-80 resize-y bg-transparent font-mono text-sm leading-7 outline-none"
              placeholder={t("learn.notePlaceholder")}
              value={content}
              onChange={(e) => {
                setContent(e.target.value);
                setSelection(null);
              }}
              onSelect={(e) => {
                const el = e.currentTarget;
                setSelection(
                  selectedNoteSection(
                    el.value,
                    el.selectionStart,
                    el.selectionEnd,
                  ),
                );
              }}
            />
          </>
        )}
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <span className="w-full text-xs text-muted-foreground mb-1">
          {t(selection ? "learn.selectionActions" : "learn.noteActions")}
        </span>
        {(["shorter", "clearer", "expand", "bullets"] as const).map(
          (action) => (
            <Button
              key={action}
              size="sm"
              variant="outline"
              disabled={busy || !content.trim() || !title.trim()}
              onClick={() => propose(action)}
            >
              {t(`learn.noteAction.${action}`)}
            </Button>
          ),
        )}
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          {t("learn.cardCountLabel")}
          <input
            aria-label={t("learn.cardCountLabel")}
            type="number"
            min={1}
            max={30}
            className="h-8 w-16 rounded-md border border-border/70 bg-background px-2 text-[13px] text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
            value={count}
            onChange={(e) =>
              setCount(Math.min(30, Math.max(1, Number(e.target.value) || 1)))
            }
          />
        </label>
        <Button
          variant="outline"
          size="sm"
          disabled={busy || !content.trim() || !title.trim()}
          onClick={() => propose("flashcards")}
        >
          {t("learn.noteFlashcards")}
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={busy || !content.trim() || !title.trim()}
          onClick={() =>
            void run(async () => {
              await save();
              const editor = editorRef.current;
              const selected = editor
                ? selectedNoteSection(
                    editor.value,
                    editor.selectionStart,
                    editor.selectionEnd,
                  )
                : null;
              setQuizSelection({ text: selected?.text });
            })
          }
        >
          {t("quiz.generate")}
        </Button>
      </div>
      {quizSelection && (
        <QuizGenerateDialog
          noteId={id}
          selection={quizSelection.text}
          onClose={() => setQuizSelection(null)}
        />
      )}
      {error && (
        <p role="alert" className="text-danger mt-4">
          {error}
        </p>
      )}
      {deck && (
        <div className="mt-5">
          <DeckArtifact
            id={deck.id}
            title={deck.title}
            count={deck.card_count}
          />
        </div>
      )}
      {proposal && (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open && !busy) setProposal(null);
          }}
        >
          <DialogContent className="max-h-[90dvh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{t("learn.reviewProposal")}</DialogTitle>
            </DialogHeader>
            <p className="text-xs text-muted-foreground">
              {t("learn.proposalHint")}
            </p>
            {proposal.content && <CardMarkdown text={proposal.content} />}{" "}
            {proposal.cards?.map((card, i) => (
              <article key={i} className="rounded-lg border border-border p-3">
                <CardMarkdown text={card.front} />
                <hr className="my-2 border-border" />
                <CardMarkdown text={card.back} />
              </article>
            ))}
            {error && (
              <p role="alert" className="text-danger">
                {error}
              </p>
            )}
            <DialogFooter>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setProposal(null)}
              >
                {t("learn.discard")}
              </Button>
              <Button
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    if (proposal.cards) {
                      setDeck(
                        await notesApi.flashcards(id, title, proposal.cards),
                      );
                    } else if (proposal.content) {
                      const next = applyNoteProposal(
                        content,
                        proposal.content,
                        proposedSelection,
                      );
                      const saved = await notesApi.save(
                        id,
                        title,
                        next,
                        note.pinned,
                      );
                      setContent(saved.content);
                      setNote(saved);
                      setSelection(null);
                    }
                    setProposal(null);
                  })
                }
              >
                {t(proposal.cards ? "learn.create" : "learn.acceptSave")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {deleting && (
        <ConfirmDelete
          warning={t("learn.deleteNoteWarning")}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            await notesApi.delete(id);
            unsavedNotes.delete(id);
            forgetLearnLists();
            navigate("/learn/notes");
          }}
        />
      )}
      {leaving && (
        <Dialog open onOpenChange={setLeaving}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("learn.unsaved")}</DialogTitle>
            </DialogHeader>
            <p className="text-sm text-muted-foreground">
              {t("learn.unsavedNote")}
            </p>
            <DialogFooter>
              <Button variant="outline" onClick={() => setLeaving(false)}>
                {t("learn.cancel")}
              </Button>
              <Button
                variant="destructive"
                onClick={() => {
                  unsavedNotes.delete(id);
                  navigate("/learn/notes");
                }}
              >
                {t("learn.discard")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}

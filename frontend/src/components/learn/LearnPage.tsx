import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams, Link } from "react-router-dom";
import { Layers, Plus, Play, Pencil, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  cardClass,
  EmptyState,
  SectionHeader,
} from "@/components/ui/primitives";
import {
  flashcardsApi,
  type Deck,
  type Flashcard,
} from "@/api/flashcardsClient";
import { notebooksApi } from "@/api/notebooksClient";
import { notesApi } from "@/api/notesClient";
import { quizzesApi } from "@/api/quizzesClient";
import { cn } from "@/lib/utils";
import { formatDate } from "@/lib/format";
import { forgetLearnLists, keepLearnList, learnList } from "@/lib/learnLists";
import { useLearnList } from "@/hooks/useLearnList";
import { useT } from "@/store/settingsStore";
import { CardMarkdown } from "./CardMarkdown";
import { CardEditor, ConfirmDelete, fieldClass } from "./LearnDialogs";
import {
  CreateButton,
  LearnCard,
  LearnCardsLoading,
  LearnCollection,
  LearnDetailHeader,
  LearnDetailPending,
  LearnGrid,
  LearnShell,
} from "./LearnFrame";
import { StudySession } from "./StudySession";
import { SourceAction } from "./SourceAction";
import { DeckCardStack } from "./DeckCardStack";
import { NoteDetail, NotesList } from "./NotesPage";
import { QuizDetail, QuizzesList } from "./QuizzesPage";
import { QuizSession } from "./QuizSession";
import { NotebooksList } from "./NotebooksPage";

function DeckEditor({
  deck,
  onClose,
  onSaved,
}: {
  deck?: Deck;
  onClose: () => void;
  onSaved: (deck: Deck) => void;
}) {
  const t = useT();
  const [title, setTitle] = useState(deck?.title ?? "");
  const [description, setDescription] = useState(deck?.description ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {t(deck ? "learn.editDeck" : "learn.create")}
          </DialogTitle>
        </DialogHeader>
        <label className="space-y-1 text-sm">
          {t("learn.deckTitle")}
          <input
            autoFocus
            maxLength={200}
            className={fieldClass}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label className="space-y-1 text-sm">
          {t("learn.description")}
          <textarea
            dir={textDirection(description)}
            maxLength={2000}
            rows={3}
            className={fieldClass}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            {t("learn.cancel")}
          </Button>
          <Button
            disabled={busy || !title.trim()}
            onClick={async () => {
              setBusy(true);
              try {
                const saved = deck
                  ? await flashcardsApi.edit(deck.id, title, description)
                  : await flashcardsApi.create(title, description);
                onSaved(saved);
                onClose();
              } catch (error) {
                setError(errorText(error, t("learn.error")));
              } finally {
                setBusy(false);
              }
            }}
          >
            {t(busy ? "learn.saving" : "learn.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DeckDetail({ id }: { id: string }) {
  const t = useT();
  const navigate = useNavigate();
  const [deck, setDeck] = useState<Deck | null>(null);
  const [error, setError] = useState("");
  const [editDeck, setEditDeck] = useState(false);
  const [editCard, setEditCard] = useState<Flashcard | "new" | null>(null);
  const [deleting, setDeleting] = useState<Flashcard | "deck" | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    flashcardsApi
      .get(id, controller.signal)
      .then(setDeck)
      .catch((error) => {
        if (!controller.signal.aborted) setError(errorText(error));
      });
    return () => controller.abort();
  }, [id]);
  const back = () => navigate("/learn/flashcards");
  if (!deck)
    return (
      <LearnDetailPending
        back={t("learn.flashcards")}
        onBack={back}
        error={error}
      />
    );
  return (
    <>
      <LearnDetailHeader
        back={t("learn.flashcards")}
        onBack={back}
        title={deck.title}
        description={deck.description}
        actions={
          <>
            <Button
              variant="ghost"
              size="icon"
              className="size-8"
              aria-label={t("learn.deleteDeck")}
              title={t("learn.deleteDeck")}
              onClick={() => setDeleting("deck")}
            >
              <Trash2 className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setEditDeck(true)}
            >
              <Pencil className="size-4" />
              {t("learn.editDeck")}
            </Button>
            <Button
              size="sm"
              disabled={!deck.card_count}
              onClick={() => navigate(`/learn/flashcards/${id}/study`)}
            >
              <Play className="size-4" />
              {t("learn.study")}
            </Button>
          </>
        }
        meta={
          <>
            <span>{t("learn.cardCount", { count: deck.card_count })}</span>
            <span>{t("learn.dueCount", { count: deck.due_count })}</span>
            {deck.source_note_id && (
              <Link
                className="hover:text-primary"
                to={`/learn/notes/${deck.source_note_id}`}
              >
                {t("learn.viewNote")}
              </Link>
            )}
            {deck.source_artifact && (
              <SourceAction
                artifact={deck.source_artifact}
                label={t("artifacts.viewSource")}
              />
            )}
            {deck.source_conversation_id && (
              <Link
                className="hover:text-primary"
                to={`/${deck.source_conversation_id}`}
              >
                {t("learn.sourceConversation")}
              </Link>
            )}
            {deck.source_document_id && (
              <SourceAction
                documentId={deck.source_document_id}
                label={t("learn.sourceDocument")}
              />
            )}
          </>
        }
      />
      <SectionHeader
        title={t("learn.cards")}
        actions={
          <Button
            variant="outline"
            size="sm"
            disabled={deck.card_count >= 100}
            onClick={() => setEditCard("new")}
          >
            <Plus className="size-4" />
            {t("learn.addCard")}
          </Button>
        }
      />
      {!deck.cards?.length && (
        <EmptyState icon={<Layers />} title={t("learn.emptyCards")} />
      )}
      <DeckCardStack key={id} count={deck.cards?.length ?? 0}>
        {deck.cards?.map((card, index) => (
          <article
            className="rounded-2xl border border-border/70 bg-card p-4 flashcard-deck-unfold"
            style={{
              animationDelay: `${Math.min(index * 35, 280)}ms`,
              animationFillMode: "both",
            }}
            key={card.id}
          >
            <div className="flex justify-between items-center mb-3">
              <span className="text-xs text-muted-foreground">{index + 1}</span>
              <div className="flex gap-1">
                <Button
                  size="icon"
                  variant="ghost"
                  title={t("learn.editCard")}
                  onClick={() => setEditCard(card)}
                >
                  <Pencil className="size-3.5" />
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  title={t("learn.delete")}
                  onClick={() => setDeleting(card)}
                >
                  <Trash2 className="size-3.5" />
                </Button>
              </div>
            </div>
            <CardMarkdown text={card.front} />
            <div className="border-t border-border/50 mt-4 pt-3 text-muted-foreground">
              <CardMarkdown text={card.back} />
            </div>
            {card.source_reference && (
              <p dir="auto" className="mt-3 text-xs text-muted-foreground">
                {card.source_reference}
              </p>
            )}
            <div className="mt-2">
              <SourceAction
                documentId={deck.source_document_id}
                conversationId={deck.source_conversation_id}
                page={card.source_page}
                chunk={card.source_chunk_id}
                artifact={card.source_artifact ?? deck.source_artifact}
              />
            </div>
          </article>
        ))}
      </DeckCardStack>
      {editDeck && (
        <DeckEditor
          deck={deck}
          onClose={() => setEditDeck(false)}
          onSaved={setDeck}
        />
      )}
      {editCard && (
        <CardEditor
          initial={editCard === "new" ? undefined : editCard}
          onReplace={
            editCard === "new"
              ? undefined
              : async (cards) =>
                  setDeck(await flashcardsApi.replace(id, editCard.id, cards))
          }
          onClose={() => setEditCard(null)}
          onSave={async (input) =>
            setDeck(
              await (editCard === "new"
                ? flashcardsApi.addCard(id, input)
                : flashcardsApi.editCard(id, editCard.id, input)),
            )
          }
        />
      )}
      {deleting && (
        <ConfirmDelete
          onClose={() => setDeleting(null)}
          onConfirm={async () => {
            if (deleting === "deck") {
              await flashcardsApi.delete(id);
              forgetLearnLists();
              navigate("/learn/flashcards");
            } else {
              await flashcardsApi.deleteCard(id, deleting.id);
              setDeck(await flashcardsApi.get(id));
            }
          }}
        />
      )}
    </>
  );
}

export function DecksList({ recent = false }: { recent?: boolean }) {
  const t = useT();
  const navigate = useNavigate();
  const { items: decks, error } = useLearnList<Deck>(
    "decks",
    flashcardsApi.list,
  );
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const query = search.trim().toLocaleLowerCase();
  const shown = decks
    ?.filter((deck) =>
      `${deck.title} ${deck.description ?? ""}`
        .toLocaleLowerCase()
        .includes(query),
    )
    .slice(0, recent ? 4 : undefined);
  return (
    <LearnCollection
      recent={recent}
      title={t(recent ? "learn.recent" : "learn.decks")}
      search={search}
      onSearch={setSearch}
      searchLabel={t("learn.searchDecks")}
      error={error}
      action={
        <CreateButton
          recent={recent}
          label={t("learn.create")}
          onClick={() => setCreating(true)}
        />
      }
    >
      {!shown ? (
        !error && <LearnCardsLoading />
      ) : !shown.length ? (
        <EmptyState
          icon={<Layers />}
          title={t(query ? "learn.noMatchingDecks" : "learn.empty")}
          description={query ? undefined : t("learn.emptyDescription")}
        />
      ) : (
        <LearnGrid>
          {shown.map((deck) => (
            <LearnCard
              key={deck.id}
              to={`/learn/flashcards/${deck.id}`}
              icon={Layers}
              title={deck.title}
              description={deck.description}
              meta={
                <>
                  <p>
                    {t("learn.cardCount", { count: deck.card_count })} ·{" "}
                    {t("learn.dueCount", { count: deck.due_count })}
                  </p>
                  <p>
                    {t("learn.lastStudied")}:{" "}
                    {deck.last_studied_at
                      ? formatDate(deck.last_studied_at)
                      : t("learn.notStudied")}
                  </p>
                </>
              }
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={!deck.card_count}
                  onClick={() => navigate(`/learn/flashcards/${deck.id}/study`)}
                >
                  {t("learn.study")}
                </Button>
              }
            />
          ))}
        </LearnGrid>
      )}
      {creating && (
        <DeckEditor
          onClose={() => setCreating(false)}
          onSaved={(deck) => navigate(`/learn/flashcards/${deck.id}`)}
        />
      )}
    </LearnCollection>
  );
}

const overviewLists = [
  ["decks", flashcardsApi.list],
  ["notebooks", notebooksApi.list],
  ["notes", (signal: AbortSignal) => notesApi.list("", signal)],
  ["quizzes", () => quizzesApi.list("")],
] as const;

function Overview() {
  const t = useT();
  const navigate = useNavigate();
  // The blocks appear together, so none of them pushes another one down.
  const [ready, setReady] = useState(() =>
    overviewLists.every(([key]) => learnList(key)),
  );
  useEffect(() => {
    if (ready) return;
    const controller = new AbortController();
    void Promise.allSettled(
      overviewLists.map(async ([key, load]) =>
        keepLearnList(key, await load(controller.signal)),
      ),
    ).then(() => {
      if (!controller.signal.aborted) setReady(true);
    });
    return () => controller.abort();
  }, [ready]);
  if (!ready) return <LearnCardsLoading count={6} />;
  return (
    <div className="space-y-9">
      <DueCards
        onReview={() => navigate("/learn/review")}
        label={t("learn.due")}
      />
      <DecksList recent />
      <NotebooksList recent />
      <NotesList recent />
      <QuizzesList recent />
    </div>
  );
}

function DueCards({
  label,
  onReview,
}: {
  label: string;
  onReview: () => void;
}) {
  const t = useT();
  const { items: decks } = useLearnList<Deck>("decks", flashcardsApi.list);
  const due = decks?.reduce((sum, deck) => sum + deck.due_count, 0) ?? 0;
  return (
    <div
      className={cn(
        cardClass,
        "flex min-h-20 items-center justify-between gap-4 px-4 py-3",
      )}
    >
      <div className="min-w-0">
        <p className="text-[13px] text-muted-foreground">{label}</p>
        <p className="mt-0.5 text-[22px] font-semibold leading-tight tabular-nums">
          {due}
        </p>
      </div>
      {due > 0 ? (
        <Button onClick={onReview}>
          <Play className="size-4" />
          {t("learn.reviewNow")}
        </Button>
      ) : (
        <p className="text-[13px] text-muted-foreground">{t("learn.noDue")}</p>
      )}
    </div>
  );
}

export function LearnPage() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { deckId, noteId, quizId } = useParams();
  if (pathname === "/learn/review") return <StudySession deckId="review" />;
  if (deckId && pathname.endsWith("/study"))
    return <StudySession key={deckId} deckId={deckId} />;
  if (quizId && pathname.endsWith("/take"))
    return (
      <QuizSession
        key={quizId}
        quizId={quizId}
        onClose={() => navigate(`/learn/quizzes/${quizId}`)}
      />
    );
  const tab =
    (["notebooks", "flashcards", "notes", "quizzes"] as const).find((key) =>
      pathname.startsWith(`/learn/${key}`),
    ) ?? "overview";
  return (
    <LearnShell active={tab}>
      {deckId ? (
        <DeckDetail key={deckId} id={deckId} />
      ) : noteId ? (
        <NoteDetail key={noteId} id={noteId} />
      ) : quizId ? (
        <QuizDetail key={quizId} id={quizId} />
      ) : tab === "notebooks" ? (
        <NotebooksList />
      ) : tab === "flashcards" ? (
        <DecksList />
      ) : tab === "notes" ? (
        <NotesList />
      ) : tab === "quizzes" ? (
        <QuizzesList />
      ) : (
        <Overview />
      )}
    </LearnShell>
  );
}

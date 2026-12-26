import { newId } from "@/lib/insecurePage";
import { Select } from "@/components/ui/select";
import { errorText } from "@/lib/errorText";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ListChecks, Loader2, Pencil, Play, Plus, Trash2 } from "lucide-react";
import {
  QUIZ_PAGE,
  quizzesApi,
  type Quiz,
  type QuizQuestion,
  type QuizAttempt,
} from "@/api/quizzesClient";
import { useT } from "@/store/settingsStore";
import { Button } from "@/components/ui/button";
import {
  cardClass,
  EmptyState,
  SectionHeader,
} from "@/components/ui/primitives";
import {
  forgetLearnLists,
  isFreshLearnList,
  keepLearnList,
  learnList,
} from "@/lib/learnLists";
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
import { fieldClass, ConfirmDelete } from "./LearnDialogs";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { SourceAction } from "./SourceAction";
import { formatDateTime } from "@/lib/format";

const blank = (): QuizQuestion => ({
  id: newId(),
  type: "short_answer",
  prompt: "",
  answer: "",
  options: [],
  explanation: "",
});

function QuizEditor({
  initial,
  onClose,
  onSaved,
}: {
  initial?: Quiz;
  onClose: () => void;
  onSaved: (quiz: Quiz) => void;
}) {
  const t = useT();
  const [title, setTitle] = useState(initial?.title ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [questions, setQuestions] = useState(initial?.questions ?? [blank()]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  function change(index: number, patch: Partial<QuizQuestion>) {
    setQuestions((q) =>
      q.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    );
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t(initial ? "quiz.edit" : "quiz.create")}</DialogTitle>
        </DialogHeader>
        <label>
          {t("quiz.title")}
          <input
            dir="auto"
            className={fieldClass}
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label>
          {t("quiz.description")}
          <textarea
            dir="auto"
            className={fieldClass}
            value={description}
            maxLength={2000}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        {questions.map((q, i) => (
          <fieldset
            key={q.id}
            className="border border-border p-4 rounded-xl space-y-3"
          >
            <legend className="px-2">
              {t("quiz.question")} {i + 1}
            </legend>
            <label>
              {t("quiz.type")}
              <Select<QuizQuestion["type"]>
                value={q.type}
                onValueChange={(type) =>
                  change(i, {
                    type,
                    options: type === "multiple_choice" ? ["", ""] : [],
                    correct_option: type === "multiple_choice" ? 0 : null,
                  })
                }
                options={[
                  { value: "short_answer", label: t("quiz.shortAnswer") },
                  { value: "multiple_choice", label: t("quiz.multipleChoice") },
                ]}
              />
            </label>
            <label className="block">
              {t("quiz.question")}
              <textarea
                dir="auto"
                className={fieldClass}
                value={q.prompt}
                maxLength={2000}
                onChange={(e) => change(i, { prompt: e.target.value })}
              />
            </label>
            {q.type === "multiple_choice" ? (
              <>
                <label className="block">
                  {t("quiz.options")}
                  <textarea
                    dir="auto"
                    className={fieldClass}
                    value={q.options.join("\n")}
                    onChange={(e) =>
                      change(i, { options: e.target.value.split("\n") })
                    }
                  />
                </label>
                <label className="block">
                  {t("quiz.correctOption")}
                  <input
                    type="number"
                    min={1}
                    max={q.options.length}
                    className={fieldClass}
                    value={(q.correct_option ?? 0) + 1}
                    onChange={(e) =>
                      change(i, { correct_option: Number(e.target.value) - 1 })
                    }
                  />
                </label>
              </>
            ) : (
              <label className="block">
                {t("quiz.expected")}
                <textarea
                  dir="auto"
                  className={fieldClass}
                  value={q.answer ?? ""}
                  maxLength={2000}
                  onChange={(e) => change(i, { answer: e.target.value })}
                />
              </label>
            )}
            <label className="block">
              {t("quiz.explanation")}
              <textarea
                dir="auto"
                className={fieldClass}
                value={q.explanation ?? ""}
                maxLength={2000}
                onChange={(e) => change(i, { explanation: e.target.value })}
              />
            </label>
            <Button
              variant="ghost"
              disabled={questions.length === 1}
              onClick={() =>
                setQuestions((previous) => previous.filter((_, j) => j !== i))
              }
            >
              {t("quiz.removeQuestion")}
            </Button>
          </fieldset>
        ))}
        <Button
          variant="outline"
          disabled={questions.length >= 20}
          onClick={() => setQuestions((q) => [...q, blank()])}
        >
          <Plus className="size-4" />
          {t("quiz.addQuestion")}
        </Button>
        {error && (
          <p role="alert" className="text-danger">
            {error}
          </p>
        )}
        <Button
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              onSaved(
                await quizzesApi.save(
                  {
                    title,
                    description,
                    questions: questions.map(({ id: _id, ...q }) => q),
                    expected_revision: initial?.revision,
                    source_conversation_id: initial?.source_conversation_id,
                    source_note_id: initial?.source_note_id,
                  },
                  initial?.id,
                ),
              );
            } catch (e) {
              setError(errorText(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          {t("learn.save")}
        </Button>
      </DialogContent>
    </Dialog>
  );
}

export function QuizzesList({ recent = false }: { recent?: boolean }) {
  const t = useT();
  const navigate = useNavigate();
  const [quizzes, setQuizzes] = useState(
    () => learnList<Quiz>("quizzes") ?? [],
  );
  const [search, setSearch] = useState("");
  const [create, setCreate] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(() => !!learnList("quizzes"));
  const [hasMore, setHasMore] = useState(
    () => learnList("quizzes")?.length === QUIZ_PAGE,
  );
  const [loadingMore, setLoadingMore] = useState(false);
  // Changes with the search, so a late page never lands in another list.
  const version = useRef(0);
  useEffect(() => {
    const current = ++version.current;
    if (!search && isFreshLearnList("quizzes")) {
      const known = learnList<Quiz>("quizzes") ?? [];
      setQuizzes(known);
      setHasMore(known.length === QUIZ_PAGE);
      return;
    }
    const timer = setTimeout(
      () => {
        quizzesApi
          .list(search)
          .then((rows) => {
            if (current !== version.current) return;
            if (!search) keepLearnList("quizzes", rows);
            setQuizzes(rows);
            setHasMore(rows.length === QUIZ_PAGE);
            setLoaded(true);
            setError("");
          })
          .catch((e) => {
            if (current === version.current) setError(errorText(e));
          });
      },
      search ? 200 : 0,
    );
    return () => {
      version.current++;
      clearTimeout(timer);
    };
  }, [search]);
  async function loadMore() {
    const current = version.current;
    setLoadingMore(true);
    try {
      const rows = await quizzesApi.list(search, quizzes.length);
      if (current !== version.current) return;
      setQuizzes((shown) => [
        ...shown,
        ...rows.filter((row) => !shown.some((quiz) => quiz.id === row.id)),
      ]);
      setHasMore(rows.length === QUIZ_PAGE);
      setError("");
    } catch (e) {
      if (current === version.current) setError(errorText(e));
    } finally {
      setLoadingMore(false);
    }
  }
  const shown = recent ? quizzes.slice(0, 4) : quizzes;
  return (
    <LearnCollection
      recent={recent}
      title={t(recent ? "quiz.recent" : "learn.quizzes")}
      search={search}
      onSearch={setSearch}
      searchLabel={t("quiz.search")}
      error={error}
      action={
        <CreateButton
          recent={recent}
          label={t("quiz.create")}
          onClick={() => setCreate(true)}
        />
      }
    >
      {!loaded ? (
        !error && <LearnCardsLoading />
      ) : !shown.length ? (
        <EmptyState
          icon={<ListChecks />}
          title={t(search.trim() ? "quiz.noResults" : "quiz.empty")}
        />
      ) : (
        <LearnGrid>
          {shown.map((quiz) => (
            <LearnCard
              key={quiz.id}
              to={`/learn/quizzes/${quiz.id}`}
              icon={ListChecks}
              title={quiz.title}
              description={quiz.description}
              meta={`${quiz.question_count} ${t("quiz.questions")}`}
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => navigate(`/learn/quizzes/${quiz.id}/take`)}
                >
                  {t("quiz.take")}
                </Button>
              }
            />
          ))}
        </LearnGrid>
      )}
      {!recent && hasMore && (
        <Button
          variant="outline"
          className="mt-4 w-full"
          disabled={loadingMore}
          onClick={() => void loadMore()}
        >
          {loadingMore && <Loader2 className="size-4 animate-spin" />}
          {t("lens.loadMore")}
        </Button>
      )}
      {create && (
        <QuizEditor
          onClose={() => setCreate(false)}
          onSaved={(quiz) => navigate(`/learn/quizzes/${quiz.id}`)}
        />
      )}
    </LearnCollection>
  );
}

export function QuizDetail({ id }: { id: string }) {
  const navigate = useNavigate();
  const t = useT();
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [editor, setEditor] = useState<Quiz | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [history, setHistory] = useState<QuizAttempt[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    Promise.all([quizzesApi.get(id), quizzesApi.history(id)])
      .then(([q, h]) => {
        if (active) {
          setQuiz(q);
          setHistory(h);
        }
      })
      .catch((e) => {
        if (active) setError(errorText(e));
      });
    return () => {
      active = false;
    };
  }, [id]);
  const back = () => navigate("/learn/quizzes");
  if (!quiz)
    return (
      <LearnDetailPending
        back={t("learn.quizzes")}
        onBack={back}
        error={error}
      />
    );
  return (
    <>
      <LearnDetailHeader
        back={t("learn.quizzes")}
        onBack={back}
        title={quiz.title}
        description={quiz.description}
        actions={
          <>
            <Button
              variant="ghost"
              size="icon"
              className="size-8"
              aria-label={t("quiz.delete")}
              title={t("quiz.delete")}
              onClick={() => setDeleting(true)}
            >
              <Trash2 className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() =>
                quizzesApi
                  .editor(quiz.id)
                  .then(setEditor)
                  .catch((e) => setError(errorText(e)))
              }
            >
              <Pencil className="size-4" />
              {t("quiz.edit")}
            </Button>
            <Button
              size="sm"
              onClick={() => navigate(`/learn/quizzes/${quiz.id}/take`)}
            >
              <Play className="size-4" />
              {t("quiz.take")}
            </Button>
          </>
        }
        meta={
          <>
            <span>
              {quiz.question_count} {t("quiz.questions")}
            </span>
            <span>{t(quiz.grounded ? "quiz.grounded" : "quiz.general")}</span>
            <SourceAction conversationId={quiz.source_conversation_id} />
            {quiz.source_note_id && (
              <Link
                className="hover:text-primary"
                to={`/learn/notes/${quiz.source_note_id}`}
              >
                {t("learn.viewNote")}
              </Link>
            )}
          </>
        }
      />
      {error && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {error}
        </p>
      )}
      <SectionHeader title={t("quiz.history")} />
      {history.length ? (
        <ul
          className={cn(cardClass, "divide-y divide-border/70 overflow-hidden")}
        >
          {history.map((attempt) => (
            <li key={attempt.id}>
              <Link
                to={`/learn/quizzes/${quiz.id}/take?attempt=${attempt.id}`}
                className="flex items-center justify-between gap-3 px-4 py-3 text-[13px] transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60"
              >
                <span>{formatDateTime(attempt.created_at)}</span>
                <span className="tabular-nums text-muted-foreground">
                  {attempt.submitted_at
                    ? `${attempt.score} / ${attempt.snapshot.questions.length}`
                    : t("quiz.resume")}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t("quiz.noAttempts")}</p>
      )}
      {editor && (
        <QuizEditor
          initial={editor}
          onClose={() => setEditor(null)}
          onSaved={(q) => {
            setQuiz(q);
            setEditor(null);
          }}
        />
      )}
      {deleting && (
        <ConfirmDelete
          warning={t("quiz.delete")}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            await quizzesApi.delete(quiz.id);
            forgetLearnLists();
            navigate("/learn/quizzes");
          }}
        />
      )}
    </>
  );
}

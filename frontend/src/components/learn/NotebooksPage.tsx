import { errorText } from "@/lib/errorText";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BookOpen } from "lucide-react";
import { notebooksApi, type Notebook } from "@/api/notebooksClient";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/primitives";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogHeader,
  DialogFooter,
} from "@/components/ui/dialog";
import { useLearnList } from "@/hooks/useLearnList";
import { useT } from "@/store/settingsStore";
import { fieldClass } from "./LearnDialogs";
import {
  CreateButton,
  LearnCard,
  LearnCardsLoading,
  LearnCollection,
  LearnGrid,
} from "./LearnFrame";
import { formatDate } from "@/lib/format";

export function NotebooksList({ recent = false }: { recent?: boolean }) {
  const t = useT();
  const navigate = useNavigate();
  const { items: notebooks, error } = useLearnList<Notebook>(
    "notebooks",
    notebooksApi.list,
  );
  const [createError, setCreateError] = useState("");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const query = search.trim().toLocaleLowerCase();
  const shown = notebooks
    ?.filter((n) =>
      `${n.title} ${n.description}`.toLocaleLowerCase().includes(query),
    )
    .slice(0, recent ? 4 : undefined);
  return (
    <LearnCollection
      recent={recent}
      title={t(recent ? "notebooks.recent" : "learn.notebooks")}
      search={search}
      onSearch={setSearch}
      searchLabel={t("notebooks.search")}
      error={error}
      action={
        <CreateButton
          recent={recent}
          label={t("notebooks.create")}
          onClick={() => setCreating(true)}
        />
      }
    >
      {!shown ? (
        !error && <LearnCardsLoading />
      ) : !shown.length ? (
        <EmptyState
          icon={<BookOpen />}
          title={t(query ? "notebooks.noResults" : "notebooks.empty")}
          description={query ? undefined : t("notebooks.description")}
        />
      ) : (
        <LearnGrid>
          {shown.map((n) => (
            <LearnCard
              key={n.id}
              to={`/learn/notebooks/${n.id}`}
              icon={BookOpen}
              title={n.title}
              description={n.description}
              meta={`${t("notebooks.items", { count: n.items.length })} · ${formatDate(n.updated_at)}`}
            />
          ))}
        </LearnGrid>
      )}
      {creating && (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open && !busy) setCreating(false);
          }}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("notebooks.create")}</DialogTitle>
            </DialogHeader>
            <label className="space-y-2 text-sm">
              {t("notebooks.title")}
              <input
                autoFocus
                className={fieldClass}
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            {createError && (
              <p role="alert" className="text-sm text-danger">
                {createError}
              </p>
            )}
            <DialogFooter>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setCreating(false)}
              >
                {t("learn.cancel")}
              </Button>
              <Button
                disabled={busy || !title.trim()}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const n = await notebooksApi.create(title.trim());
                    navigate(`/learn/notebooks/${n.id}`);
                  } catch (e) {
                    setCreateError(errorText(e));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {t(busy ? "learn.saving" : "notebooks.create")}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </LearnCollection>
  );
}

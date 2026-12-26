import { fieldClass } from "@/components/ui/field";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import {
  FileText,
  FolderKanban,
  Loader2,
  MessageSquare,
  NotebookPen,
  Package,
  Search,
} from "lucide-react";
import {
  searchKinds,
  searchResultPath,
  searchWorkspace,
  type SearchGroups,
  type SearchKind,
} from "@/api/globalSearchClient";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";

const icons = {
  chats: MessageSquare,
  projects: FolderKanban,
  documents: FileText,
  artifacts: Package,
  notes: NotebookPen,
};
const filters = ["all", ...searchKinds] as const;

export function GlobalSearchDialog({
  open,
  onClose,
  onOpenResult,
}: {
  open: boolean;
  onClose: () => void;
  onOpenResult: (path: string) => void;
}) {
  const t = useT();
  const input = useRef<HTMLInputElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent
        className="flex max-h-[80dvh] max-w-2xl flex-col gap-0 overflow-hidden p-0"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          previousFocus.current =
            document.activeElement instanceof HTMLElement
              ? document.activeElement
              : null;
          input.current?.focus();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (previousFocus.current?.getClientRects().length)
            previousFocus.current.focus();
        }}
      >
        <DialogTitle className="px-5 pt-4 pb-3 pe-12 text-[15px] font-semibold">
          {t("globalSearch.title")}
        </DialogTitle>
        <DialogDescription className="sr-only">
          {t("globalSearch.keyboard")}
        </DialogDescription>
        {open && <SearchPanel input={input} onOpenResult={onOpenResult} />}
      </DialogContent>
    </Dialog>
  );
}

function SearchPanel({
  input,
  onOpenResult,
}: {
  input: React.RefObject<HTMLInputElement | null>;
  onOpenResult: (path: string) => void;
}) {
  const t = useT();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<SearchKind | "all">("all");
  const [groups, setGroups] = useState<SearchGroups>({});
  const [phase, setPhase] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );
  const [selected, setSelected] = useState(0);
  const trimmed = query.trim();
  const sections = searchKinds
    .map((type) => ({
      type,
      results: (groups[type] ?? []).map((item) => ({ ...item, type })),
    }))
    .filter((section) => section.results.length > 0);
  const results = sections.flatMap((section) => section.results);
  const active = results[selected];

  useEffect(() => {
    if (!trimmed) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void searchWorkspace(trimmed, kind, controller.signal)
        .then((value) => {
          if (controller.signal.aborted) return;
          setGroups(value);
          setPhase("ready");
        })
        .catch(() => {
          if (!controller.signal.aborted) setPhase("error");
        });
    }, 230);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [trimmed, kind]);

  function resetResults(value: string) {
    setGroups({});
    setSelected(0);
    setPhase(value ? "loading" : "idle");
  }

  function onSearchKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || results.length === 0) return;
    if (event.key === "Enter" && active) {
      event.preventDefault();
      onOpenResult(searchResultPath(active.type, active));
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const direction = event.key === "ArrowDown" ? 1 : -1;
      const next = (selected + direction + results.length) % results.length;
      setSelected(next);
      document
        .getElementById(`${listId}-${next}`)
        ?.scrollIntoView({ block: "nearest" });
    }
  }

  const status = {
    idle: "globalSearch.prompt",
    loading: "globalSearch.loading",
    ready: "globalSearch.empty",
    error: "globalSearch.error",
  }[phase];
  let index = 0;

  return (
    <>
      <div className="shrink-0 space-y-3 px-4 pb-3">
        <div className="relative">
          <Search
            className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <input
            ref={input}
            value={query}
            maxLength={200}
            role="combobox"
            aria-label={t("globalSearch.title")}
            aria-controls={listId}
            aria-expanded={results.length > 0}
            aria-activedescendant={active ? `${listId}-${selected}` : undefined}
            autoComplete="off"
            placeholder={t("globalSearch.placeholder")}
            className={cn(fieldClass, "h-9 w-full pe-3 ps-9")}
            onChange={(event) => {
              const value = event.target.value;
              setQuery(value);
              if (value.trim() !== trimmed) resetResults(value.trim());
            }}
            onKeyDown={onSearchKey}
          />
        </div>
        <div
          role="group"
          aria-label={t("globalSearch.filters")}
          className="flex flex-wrap gap-1"
        >
          {filters.map((filter) => (
            <Button
              key={filter}
              size="xs"
              variant={kind === filter ? "secondary" : "ghost"}
              aria-pressed={kind === filter}
              onClick={() => {
                if (filter !== kind) {
                  setKind(filter);
                  resetResults(trimmed);
                }
                input.current?.focus();
              }}
            >
              {t(`globalSearch.${filter}`)}
            </Button>
          ))}
        </div>
      </div>

      {results.length === 0 && (
        <p
          role={phase === "error" ? "alert" : "status"}
          className="flex min-h-28 items-center justify-center gap-2 border-t border-border/60 px-5 text-center text-sm text-muted-foreground"
        >
          {phase === "loading" && (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          )}
          {t(status)}
        </p>
      )}
      <div
        id={listId}
        role="listbox"
        aria-label={t("globalSearch.results")}
        hidden={!results.length}
        className="min-h-0 overflow-y-auto border-t border-border/60 px-2 py-2"
      >
        {sections.map(({ type, results: items }) => {
          const Icon = icons[type];
          return (
            <div key={type} role="group" aria-labelledby={`${listId}-${type}`}>
              <div
                id={`${listId}-${type}`}
                className="px-3 pt-2 pb-1 text-xs font-medium text-muted-foreground"
              >
                {t(`globalSearch.${type}`)}
              </div>
              {items.map((item) => {
                const position = index++;
                return (
                  <div
                    key={item.id}
                    id={`${listId}-${position}`}
                    role="option"
                    aria-selected={position === selected}
                    className={cn(
                      "flex cursor-pointer items-start gap-3 rounded-lg px-3 py-2.5 hover:bg-accent",
                      position === selected && "bg-accent",
                    )}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => onOpenResult(searchResultPath(type, item))}
                  >
                    <Icon
                      className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-baseline gap-x-2">
                        <span
                          dir="auto"
                          className="align-interface min-w-0 truncate text-sm font-medium"
                        >
                          {item.title || t("chat.newChat")}
                        </span>
                        {item.project_name && (
                          <span
                            dir="auto"
                            className="align-interface max-w-full truncate text-xs text-muted-foreground"
                          >
                            {item.project_name}
                          </span>
                        )}
                      </div>
                      {item.snippet && (
                        <p
                          dir="auto"
                          className="align-interface mt-0.5 line-clamp-2 wrap-break-word text-xs leading-relaxed text-muted-foreground"
                        >
                          {item.snippet}
                        </p>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
      <div
        aria-hidden="true"
        className="hidden shrink-0 items-center gap-4 border-t border-border/60 px-5 py-2 text-xs text-muted-foreground sm:flex"
      >
        <span>
          <kbd className="me-1">↑ ↓</kbd>
          {t("globalSearch.navigate")}
        </span>
        <span>
          <kbd className="me-1">↵</kbd>
          {t("globalSearch.open")}
        </span>
        <span>
          <kbd className="me-1">Esc</kbd>
          {t("sidebar.searchHintClose")}
        </span>
      </div>
    </>
  );
}

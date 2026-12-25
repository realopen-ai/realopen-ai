import { useEffect, useState } from "react";
import { AlertCircle, Loader2, Search } from "lucide-react";
import { fetchConversations, type ConversationDTO } from "@/api/client";
import { errorText } from "@/lib/errorText";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useT } from "@/store/settingsStore";

const LIMIT = 50;

/** Choose the chat a private document belongs to; any chat can be searched. */
export function ConversationPicker({
  value,
  onChange,
  disabled = false,
}: {
  value: string;
  onChange: (id: string) => void;
  disabled?: boolean;
}) {
  const t = useT();
  const [search, setSearch] = useState("");
  const [chats, setChats] = useState<ConversationDTO[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      fetchConversations(LIMIT, 0, undefined, search.trim())
        .then((rows) => {
          if (!active) return;
          setChats(rows);
          setError("");
        })
        .catch((reason) => {
          if (active) setError(errorText(reason));
        });
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [search, attempt]);

  return (
    <div className="space-y-2">
      <div className="relative">
        <Search className="pointer-events-none absolute start-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground/80" />
        <input
          type="search"
          value={search}
          disabled={disabled}
          maxLength={200}
          onChange={(event) => {
            setSearch(event.target.value);
            // A chat that may leave the list must not stay chosen unseen.
            onChange("");
          }}
          aria-label={t("workspace.documents.searchConversations")}
          placeholder={t("workspace.documents.searchConversations")}
          className="h-9 w-full rounded-lg border border-border/60 bg-transparent ps-8 pe-2.5 text-[13px] text-foreground outline-none transition-colors placeholder:text-muted-foreground/80 focus:border-primary/50"
        />
      </div>
      {error ? (
        <div
          role="alert"
          className="flex items-center gap-1.5 text-[12px] text-danger"
        >
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          {error}
          <button
            type="button"
            onClick={() => setAttempt((current) => current + 1)}
            className="font-medium underline underline-offset-4"
          >
            {t("common.retry")}
          </button>
        </div>
      ) : chats === null ? (
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
      ) : chats.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">
          {t(
            search.trim()
              ? "workspace.documents.noConversationMatch"
              : "workspace.documents.noConversations",
          )}
        </p>
      ) : (
        <div
          role="radiogroup"
          aria-label={t("workspace.documents.attachConversation")}
          className="max-h-44 overflow-y-auto rounded-lg border border-border/60 p-1"
        >
          {chats.map((chat) => (
            <label
              key={chat.id}
              className={cn(
                "flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[13px] text-foreground transition-colors hover:bg-surface-hover",
                chat.id === value && "bg-primary/10",
              )}
            >
              <input
                type="radio"
                name="document-conversation"
                className="accent-primary"
                checked={chat.id === value}
                disabled={disabled}
                onChange={() => onChange(chat.id)}
              />
              <span dir="auto" className="min-w-0 flex-1 truncate">
                {chat.title || t("workspace.documents.untitled")}
              </span>
              <span className="shrink-0 text-[11px] text-muted-foreground">
                {formatDate(chat.createdAt)}
              </span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

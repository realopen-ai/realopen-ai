import { useEffect, useRef, useState } from "react";
import {
  Archive,
  ArchiveRestore,
  Clock,
  Download,
  Loader2,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  ShieldQuestion,
  Trash2,
} from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useChatStore, type Conversation } from "@/store/chatStore";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import { exportConversation } from "@/lib/conversationExport";
import {
  isConversationStreaming,
  isWaitingForApproval,
} from "@/lib/conversationActivity";

interface ConversationItemProps {
  conv: Conversation;
  active: boolean;
  collapsed: boolean;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}

/**
 * A single conversation row in the sidebar.
 *
 * Hovering the row reveals a three-dots button that opens a dropdown menu
 * with: Rename (inline edit), Pin chat, Archive and Delete (two-step
 * confirm). Pinned conversations show a pin icon instead of the chat
 * bubble.
 *
 * When the sidebar is collapsed the row shrinks to a centered icon with
 * a tooltip (conversation title) and a quiet selected state (surface +
 * 2px primary indicator on the leading edge).
 */
export function ConversationItem({
  conv,
  active,
  collapsed,
  onSelect,
  onDelete,
}: ConversationItemProps) {
  const t = useT();
  const renameConversation = useChatStore((s) => s.renameConversation);
  const togglePinConversation = useChatStore((s) => s.togglePinConversation);
  const toggleArchiveConversation = useChatStore(
    (s) => s.toggleArchiveConversation,
  );

  const [renaming, setRenaming] = useState(false);
  const [draftTitle, setDraftTitle] = useState(conv.title);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [exportFailed, setExportFailed] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const isStreaming = isConversationStreaming(conv);

  // Focus + select the whole title when entering rename mode
  useEffect(() => {
    if (renaming) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [renaming]);

  const startRename = () => {
    setDraftTitle(conv.title);
    setRenaming(true);
  };

  const commitRename = () => {
    if (!renaming) return;
    setRenaming(false);
    const clean = draftTitle.trim();
    if (clean && clean !== conv.title) {
      renameConversation(conv.id, clean);
    }
  };

  const cancelRename = () => {
    setRenaming(false);
    setDraftTitle(conv.title);
  };

  const activityIcon = isWaitingForApproval(conv) ? (
    <ShieldQuestion
      className="size-4 shrink-0 text-primary"
      aria-label={t("sidebar.waitingForApproval")}
    />
  ) : (
    <Loader2
      className="size-4 shrink-0 animate-spin text-primary"
      aria-label={t("sidebar.generating")}
    />
  );

  const leadIcon =
    isStreaming && collapsed ? (
      activityIcon
    ) : conv.temporary ? (
      <Clock
        className="size-4 shrink-0 text-primary"
        aria-label={t("temporaryChat.title")}
      />
    ) : conv.pinned ? (
      <Pin className="size-4 shrink-0 text-primary fill-primary/20" />
    ) : (
      collapsed && (
        <MessageSquare
          className={cn(
            "size-4 shrink-0",
            active ? "text-foreground/70" : "text-muted-foreground",
          )}
        />
      )
    );

  // ── Collapsed rail row: centered icon + tooltip + selected indicator ──
  if (collapsed) {
    return (
      <Tooltip delayDuration={300}>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={conv.title}
            aria-current={active ? "page" : undefined}
            onClick={() => !renaming && onSelect(conv.id)}
            className={cn(
              "relative flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring/60",
              active
                ? "bg-surface-selected text-foreground"
                : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
            )}
          >
            {active && (
              <span className="absolute start-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-primary" />
            )}
            {leadIcon}
          </button>
        </TooltipTrigger>
        <TooltipContent
          side="right"
          sideOffset={8}
          className="max-w-52 truncate"
        >
          {conv.temporary
            ? `${t("temporaryChat.title")} · ${conv.title}`
            : conv.title}
        </TooltipContent>
      </Tooltip>
    );
  }

  // ── Expanded row ────────────────────────────────────────────────────
  return (
    <div
      onClick={() => !renaming && onSelect(conv.id)}
      className={cn(
        "group flex h-9 w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 transition-colors has-[[data-open-chat]:focus-visible]:ring-2 has-[[data-open-chat]:focus-visible]:ring-ring/60",
        active
          ? "bg-surface-selected text-foreground"
          : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
      )}
    >
      {leadIcon}

      {renaming ? (
        <input
          ref={inputRef}
          value={draftTitle}
          onChange={(e) => setDraftTitle(e.target.value)}
          onClick={(e) => e.stopPropagation()}
          onBlur={commitRename}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") {
              commitRename();
            } else if (e.key === "Escape") {
              cancelRename();
            }
          }}
          className="h-7 w-full min-w-0 flex-1 rounded-md border border-border bg-background px-1.5 text-[13px] text-foreground outline-none transition-colors focus:border-primary/60 focus:ring-2 focus:ring-primary/25"
          aria-label={t("sidebar.rename")}
          maxLength={120}
        />
      ) : (
        <>
          <button
            type="button"
            data-open-chat
            dir="auto"
            aria-current={active ? "page" : undefined}
            onClick={(e) => {
              e.stopPropagation();
              onSelect(conv.id);
            }}
            className="align-interface min-w-0 flex-1 cursor-pointer truncate text-[13.5px] outline-none"
            title={conv.title}
          >
            {conv.title}
          </button>

          {conv.temporary && (
            <span className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium text-primary">
              {t("temporaryChat.badge")}
            </span>
          )}
          {isStreaming || conv.saving ? (
            activityIcon
          ) : (
            <DropdownMenu
              open={menuOpen}
              onOpenChange={(open) => {
                setMenuOpen(open);
                // Reset the two-step delete confirm when the menu closes
                if (!open) setConfirmDelete(false);
                if (open) setExportFailed(false);
              }}
            >
              <DropdownMenuTrigger asChild onClick={(e) => e.stopPropagation()}>
                <button
                  aria-label={t("sidebar.options")}
                  className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-muted-foreground opacity-0 transition-opacity hover:bg-secondary hover:text-foreground focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 group-hover:opacity-100 data-[state=open]:opacity-100"
                >
                  <MoreHorizontal className="size-4" />
                </button>
              </DropdownMenuTrigger>

              <DropdownMenuContent
                align="end"
                onClick={(e) => e.stopPropagation()}
              >
                <DropdownMenuItem onSelect={() => startRename()}>
                  <Pencil />
                  {t("sidebar.rename")}
                </DropdownMenuItem>

                {!conv.temporary && (
                  <>
                    <DropdownMenuItem
                      onSelect={() => togglePinConversation(conv.id)}
                    >
                      {conv.pinned ? <PinOff /> : <Pin />}
                      {conv.pinned
                        ? t("sidebar.unpinChat")
                        : t("sidebar.pinChat")}
                    </DropdownMenuItem>

                    <DropdownMenuItem
                      onSelect={() => toggleArchiveConversation(conv.id)}
                    >
                      {conv.archived ? <ArchiveRestore /> : <Archive />}
                      {conv.archived
                        ? t("sidebar.unarchiveChat")
                        : t("sidebar.archiveChat")}
                    </DropdownMenuItem>
                  </>
                )}

                <DropdownMenuItem
                  onSelect={(e) => {
                    // Close once saved: a failure is shown in the menu.
                    e.preventDefault();
                    setExportFailed(false);
                    exportConversation(conv).then(
                      () => setMenuOpen(false),
                      () => setExportFailed(true),
                    );
                  }}
                >
                  <Download />
                  {t(
                    exportFailed
                      ? "sidebar.exportFailed"
                      : "sidebar.exportChat",
                  )}
                </DropdownMenuItem>

                <DropdownMenuSeparator />

                <DropdownMenuItem
                  onSelect={(e) => {
                    if (!confirmDelete) {
                      // First click arms the confirm; keep the menu open
                      e.preventDefault();
                      setConfirmDelete(true);
                    } else {
                      onDelete(conv.id);
                    }
                  }}
                  className={cn(
                    "text-danger focus:text-danger focus:bg-destructive/10 [&_svg]:text-danger",
                    confirmDelete && "bg-destructive/10 font-semibold",
                  )}
                >
                  <Trash2 />
                  {confirmDelete
                    ? t("sidebar.confirmDelete")
                    : t("sidebar.delete")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </>
      )}
    </div>
  );
}

import type { PinnedArtifact } from "@/api/artifactsClient";

export interface SourceSelection {
  conversationId: string | null;
  pinnedArtifact?: PinnedArtifact;
  command: string;
  ids: string[];
  titles: Record<string, string>;
}

export interface AttachedFile {
  file: File;
  type: "image" | "document";
  previewUrl?: string;
}

export interface ChatDraft<Attachment = unknown> {
  input: string;
  attachments: Attachment[];
  sourceSelection?: SourceSelection;
  /** A temporary chat leaves nothing behind, so its draft is not stored. */
  temporary?: boolean;
}

const STORAGE_KEY = "realopen-chat-drafts";

/**
 * Unsent messages by conversation; "" is a new one. The text survives a reload
 * of this tab and goes away with it. Attached files cannot be stored.
 */
export class ChatDrafts<Attachment = unknown> {
  private drafts = new Map<string, ChatDraft<Attachment>>();

  constructor() {
    try {
      const saved: unknown = JSON.parse(
        sessionStorage.getItem(STORAGE_KEY) ?? "[]",
      );
      if (!Array.isArray(saved)) return;
      for (const [key, draft] of saved)
        if (typeof key === "string" && typeof draft?.input === "string")
          this.drafts.set(key, { ...draft, attachments: [] });
    } catch {
      /* Drafts are optional. */
    }
  }

  get(key: string): ChatDraft<Attachment> | undefined {
    return this.drafts.get(key);
  }

  set(key: string, draft: ChatDraft<Attachment>): void {
    if (draft.input || draft.attachments.length) this.drafts.set(key, draft);
    else if (!this.drafts.delete(key)) return;
    this.store();
  }

  hasAttachments(): boolean {
    return [...this.drafts.values()].some((draft) => draft.attachments.length);
  }

  delete(key: string): void {
    if (this.drafts.delete(key)) this.store();
  }

  /** The same conversation, under another ID. */
  move(from: string, to: string): void {
    const draft = this.drafts.get(from);
    if (!draft) return;
    this.drafts.delete(from);
    this.drafts.set(to, draft);
    this.store();
  }

  private store(): void {
    const kept = [...this.drafts]
      // A "local-" conversation was never saved: it is gone after a reload.
      .filter(
        ([key, draft]) =>
          draft.input && !draft.temporary && !key.startsWith("local-"),
      )
      .map(([key, { input, sourceSelection }]) => [
        key,
        { input, sourceSelection },
      ]);
    try {
      if (kept.length)
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(kept));
      else sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      /* Drafts are optional. */
    }
  }
}

export const chatDrafts = new ChatDrafts<AttachedFile>();

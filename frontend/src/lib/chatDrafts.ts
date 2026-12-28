import type { PinnedArtifact } from "@/api/artifactsClient";
import { BrowserDraftFiles, type DraftFiles } from "./draftFiles.ts";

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

/** A "local-" conversation was never saved: it is gone after a reload. */
const isStorable = (key: string, draft: ChatDraft) =>
  !draft.temporary && !key.startsWith("local-");

/**
 * Unsent messages by conversation; "" is a new one. They survive a reload of
 * this tab, and their files do so where the browser can keep them.
 */
export class ChatDrafts<Attachment = unknown> {
  private drafts = new Map<string, ChatDraft<Attachment>>();
  /** Settles once the files from before a reload are back in the drafts. */
  readonly restored: Promise<void>;
  /** Changes of the kept files, one after the other. */
  private writing: Promise<void>;
  /** Conversations with kept files, and the attachments if all are kept. */
  private kept = new Map<string, Attachment[] | null>();
  private files?: DraftFiles<Attachment>;
  /** Frees what an attachment holds once its draft is thrown away. */
  private release?: (attachment: Attachment) => void;

  constructor(
    files?: DraftFiles<Attachment>,
    release?: (attachment: Attachment) => void,
  ) {
    this.files = files;
    this.release = release;
    this.loadText();
    this.restored = this.writing = this.loadFiles();
  }

  private loadText(): void {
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

  private async loadFiles(): Promise<void> {
    try {
      for (const [key, files] of (await this.files?.load()) ?? []) {
        const draft = this.drafts.get(key);
        // Something may have been attached since the page was opened.
        const added = draft?.attachments ?? [];
        const attachments = added.length ? [...files, ...added] : files;
        this.kept.set(key, added.length ? null : attachments);
        this.drafts.set(key, { input: "", ...draft, attachments });
      }
    } catch {
      this.files = undefined;
    }
    for (const key of new Set([...this.drafts.keys(), ...this.kept.keys()]))
      this.storeFiles(key);
  }

  get(key: string): ChatDraft<Attachment> | undefined {
    return this.drafts.get(key);
  }

  set(key: string, draft: ChatDraft<Attachment>): void {
    const before = this.drafts.get(key);
    if (draft.input || draft.attachments.length) this.drafts.set(key, draft);
    else if (!this.drafts.delete(key)) return;
    this.store();
    if (
      before?.attachments !== draft.attachments ||
      before.temporary !== draft.temporary
    )
      this.storeFiles(key);
  }

  /** Whether a reload would lose attached files. */
  hasUnsafeFiles(): boolean {
    return [...this.drafts].some(
      ([key, { attachments }]) =>
        attachments.length && this.kept.get(key) !== attachments,
    );
  }

  delete(key: string): void {
    const remove = () => {
      const draft = this.drafts.get(key);
      if (!draft) return;
      this.drafts.delete(key);
      if (this.release) draft.attachments.forEach(this.release);
      this.store();
      this.storeFiles(key);
    };
    remove();
    // Its files may still be on their way back.
    void this.restored.then(remove);
  }

  /** The same conversation, under another ID. */
  move(from: string, to: string): void {
    const draft = this.drafts.get(from);
    if (!draft) return;
    this.drafts.delete(from);
    this.drafts.set(to, draft);
    this.store();
    this.storeFiles(from);
    this.storeFiles(to);
  }

  /** Bring the kept files of a conversation in line with its draft. */
  private storeFiles(key: string): void {
    if (!this.files) return;
    const wanted = () => {
      const draft = this.drafts.get(key);
      return draft && isStorable(key, draft) ? draft.attachments : [];
    };
    this.writing = this.writing.then(async () => {
      const attachments = wanted();
      try {
        if (attachments.length) {
          if (this.kept.get(key) === attachments) return;
          this.kept.set(key, null);
          const complete = await this.files!.save(
            key,
            attachments,
            () => wanted() === attachments,
          );
          if (complete) this.kept.set(key, attachments);
          return;
        }
      } catch {
        /* Too large for this browser: keep nothing, as without storage. */
      }
      if (this.kept.has(key))
        await this.files!.delete(key).then(
          () => this.kept.delete(key),
          () => {},
        );
    });
  }

  private store(): void {
    const kept = [...this.drafts]
      .filter(([key, draft]) => draft.input && isStorable(key, draft))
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

export const chatDrafts = new ChatDrafts<AttachedFile>(
  new BrowserDraftFiles(),
  ({ previewUrl }) => previewUrl && URL.revokeObjectURL(previewUrl),
);

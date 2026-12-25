import type { AttachedFile } from "@/lib/chatDrafts";

/** Where the files of unsent messages are kept, so that they survive a reload. */
export interface DraftFiles<Attachment> {
  /** The files kept for this tab, by conversation. */
  load(): Promise<Map<string, Attachment[]>>;
  /** Whether all the files are kept. `wanted` is asked right before writing. */
  save(
    key: string,
    attachments: Attachment[],
    wanted: () => boolean,
  ): Promise<boolean>;
  delete(key: string): Promise<void>;
}

interface Entry {
  id: string;
  key: string;
  savedAt: number;
  files: {
    name: string;
    mime: string;
    lastModified: number;
    type: AttachedFile["type"];
    bytes: ArrayBuffer;
  }[];
}

const DATABASE = "realopen-chat-drafts";
const TAB_KEY = "realopen-chat-draft-tab";
const MAX_BYTES = 50 * 1024 ** 2;
/** Files of a tab that was closed are removed after this time. */
const MAX_AGE_MS = 3 * 24 * 60 * 60 * 1000;

const settled = <T>(request: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

const finished = (transaction: IDBTransaction) =>
  new Promise<void>((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = transaction.onerror = () => reject(transaction.error);
  });

/** Like the text of a draft, its files belong to one tab. */
function tabId(): string {
  let id = sessionStorage.getItem(TAB_KEY);
  if (!id) {
    id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    sessionStorage.setItem(TAB_KEY, id);
  }
  return id;
}

/** Every method rejects when the browser does not allow storage. */
export class BrowserDraftFiles implements DraftFiles<AttachedFile> {
  private database: Promise<IDBDatabase> | undefined;

  private open(): Promise<IDBDatabase> {
    return (this.database ??= (async () => {
      const request = indexedDB.open(DATABASE, 1);
      request.onupgradeneeded = () =>
        request.result
          .createObjectStore("files", { keyPath: "id" })
          .createIndex("savedAt", "savedAt");
      return settled(request);
    })());
  }

  async load(): Promise<Map<string, AttachedFile[]>> {
    const tab = `${tabId()}|`;
    const store = (await this.open())
      .transaction("files", "readwrite")
      .objectStore("files");
    const entries: Entry[] = await settled(
      store.getAll(IDBKeyRange.bound(tab, `${tab}\uffff`)),
    );
    const old = await settled(
      store
        .index("savedAt")
        .getAllKeys(IDBKeyRange.upperBound(Date.now() - MAX_AGE_MS)),
    );
    for (const id of old) if (!String(id).startsWith(tab)) store.delete(id);
    return new Map(
      entries.map(({ key, files }) => [
        key,
        files.map(({ name, mime, lastModified, type, bytes }) => {
          const file = new File([bytes], name, { type: mime, lastModified });
          return type === "image"
            ? { file, type, previewUrl: URL.createObjectURL(file) }
            : { file, type };
        }),
      ]),
    );
  }

  async save(
    key: string,
    attachments: AttachedFile[],
    wanted: () => boolean,
  ): Promise<boolean> {
    const files: Entry["files"] = [];
    let size = 0;
    for (const { file, type } of attachments) {
      if (size + file.size > MAX_BYTES) continue;
      size += file.size;
      files.push({
        name: file.name,
        mime: file.type,
        lastModified: file.lastModified,
        type,
        // A copy: the original may be changed or removed on the computer.
        bytes: await file.arrayBuffer(),
      });
    }
    const database = await this.open();
    if (!wanted()) return false;
    const transaction = database.transaction("files", "readwrite");
    transaction.objectStore("files").put({
      id: `${tabId()}|${key}`,
      key,
      savedAt: Date.now(),
      files,
    } satisfies Entry);
    await finished(transaction);
    return files.length === attachments.length;
  }

  async delete(key: string): Promise<void> {
    const transaction = (await this.open()).transaction("files", "readwrite");
    transaction.objectStore("files").delete(`${tabId()}|${key}`);
    await finished(transaction);
  }
}

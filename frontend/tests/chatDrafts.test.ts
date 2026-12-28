import assert from "node:assert/strict";
import test from "node:test";

const stored = new Map<string, string>();
Object.defineProperty(globalThis, "sessionStorage", {
  configurable: true,
  value: {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
    removeItem: (key: string) => void stored.delete(key),
  },
});
const { ChatDrafts } = await import("../src/lib/chatDrafts.ts");

test("the text of a draft survives a reload, its files do not", () => {
  stored.clear();
  const drafts = new ChatDrafts<string>();
  drafts.set("a", { input: "hello", attachments: ["file"] });
  drafts.set("", { input: "", attachments: ["file"] });
  const reloaded = new ChatDrafts<string>();
  assert.equal(reloaded.get("a")?.input, "hello");
  assert.deepEqual(reloaded.get("a")?.attachments, []);
  assert.equal(reloaded.get(""), undefined);

  reloaded.set("a", { input: "", attachments: [] });
  assert.equal(stored.size, 0);
});

test("temporary and unsaved conversations are never stored", () => {
  stored.clear();
  const drafts = new ChatDrafts();
  drafts.set("", { input: "typed", attachments: [] });
  // The same text, once the chat is made temporary.
  drafts.set("", { input: "typed", attachments: [], temporary: true });
  drafts.set("local-1", { input: "later", attachments: [] });
  assert.equal(stored.size, 0);
  assert.equal(drafts.get("")?.input, "typed");

  drafts.move("local-1", "real");
  assert.equal(new ChatDrafts().get("real")?.input, "later");
});

test("unreadable storage is ignored", () => {
  for (const value of ["{broken", "{}", "[1]", '[["a",{"input":3}]]']) {
    stored.set("realopen-chat-drafts", value);
    assert.equal(new ChatDrafts().get("a"), undefined);
  }
});

/** Storage that outlives a page, as the browser database does. */
function fakeFiles(disk = new Map<string, string[]>()) {
  const written: string[] = [];
  return {
    disk,
    written,
    load: async () =>
      new Map([...disk].map(([key, files]) => [key, [...files]])),
    async save(key: string, files: string[], wanted: () => boolean) {
      await Promise.resolve();
      if (!wanted()) return false;
      const kept = files.filter((file) => file !== "huge");
      disk.set(key, kept);
      written.push(...kept);
      return kept.length === files.length;
    },
    async delete(key: string) {
      disk.delete(key);
    },
  };
}
const settle = () => new Promise<void>((resolve) => setTimeout(resolve, 5));

test("attached files come back after a reload until they are sent", async () => {
  stored.clear();
  const files = fakeFiles();
  const drafts = new ChatDrafts<string>(files);
  drafts.set("a", { input: "hello", attachments: ["one"] });
  drafts.set("", { input: "", attachments: ["two"] });
  assert.equal(drafts.hasUnsafeFiles(), true);
  await settle();
  assert.equal(drafts.hasUnsafeFiles(), false);

  const reloaded = new ChatDrafts<string>(files);
  // The composer shows the text before the files are back.
  reloaded.set("a", { input: "hello", attachments: [] });
  reloaded.set("", { input: "", attachments: [] });
  await reloaded.restored;
  assert.deepEqual(reloaded.get("a"), { input: "hello", attachments: ["one"] });
  assert.deepEqual(reloaded.get("")?.attachments, ["two"]);
  assert.equal(reloaded.hasUnsafeFiles(), false);

  reloaded.set("a", { input: "", attachments: [] });
  reloaded.delete("");
  await settle();
  assert.equal(files.disk.size, 0);
});

test("files follow a chat to its real ID and leave with a deleted one", async () => {
  stored.clear();
  const files = fakeFiles();
  const drafts = new ChatDrafts<string>(files);
  drafts.set("local-1", { input: "", attachments: ["one"] });
  await settle();
  assert.equal(files.disk.size, 0);
  assert.equal(drafts.hasUnsafeFiles(), true);
  drafts.move("local-1", "real");
  await settle();
  assert.deepEqual([...files.disk], [["real", ["one"]]]);
  drafts.move("real", "other");
  await settle();
  assert.deepEqual([...files.disk], [["other", ["one"]]]);

  // Deleted before its files are back.
  const reloaded = new ChatDrafts<string>(files);
  reloaded.delete("other");
  await settle();
  assert.equal(reloaded.get("other"), undefined);
  assert.equal(files.disk.size, 0);
});

test("files of a temporary chat are never written", async () => {
  stored.clear();
  const files = fakeFiles();
  const drafts = new ChatDrafts<string>(files);
  const secret = ["secret"];
  drafts.set("t", { input: "", attachments: secret, temporary: true });
  await settle();
  // Made temporary while its files are on their way to the disk.
  drafts.set("", { input: "", attachments: secret });
  await Promise.resolve();
  drafts.set("", { input: "", attachments: secret, temporary: true });
  await settle();
  assert.deepEqual(files.written, []);
  assert.equal(drafts.hasUnsafeFiles(), true);

  // Made temporary later, and a normal chat again.
  drafts.set("", { input: "", attachments: secret });
  await settle();
  assert.deepEqual(files.disk.get(""), secret);
  drafts.set("", { input: "", attachments: secret, temporary: true });
  await settle();
  assert.equal(files.disk.size, 0);
  drafts.set("", { input: "", attachments: secret });
  await settle();
  assert.deepEqual(files.disk.get(""), secret);
  assert.equal(stored.size, 0);
});

test("files that cannot be kept are reported as unsafe", async () => {
  stored.clear();
  const large = new ChatDrafts<string>(fakeFiles());
  large.set("a", { input: "", attachments: ["one", "huge"] });
  await settle();
  assert.equal(large.hasUnsafeFiles(), true);

  const refuse = () => Promise.reject(new Error("not allowed"));
  const disk = new Map([["a", ["one"]]]);
  for (const files of [
    { load: refuse, save: refuse, delete: refuse },
    { ...fakeFiles(disk), save: refuse },
  ]) {
    const drafts = new ChatDrafts<string>(files);
    await drafts.restored;
    drafts.set("a", { input: "x", attachments: ["one", "two"] });
    await settle();
    assert.equal(drafts.hasUnsafeFiles(), true);
    assert.deepEqual(drafts.get("a")?.attachments, ["one", "two"]);
  }
  // An older set of files would be wrong after a reload.
  assert.equal(disk.size, 0);
});

test("deleting a draft frees its files, once", async () => {
  stored.clear();
  const freed: string[] = [];
  const drafts = new ChatDrafts<string>(undefined, (file) => freed.push(file));
  await drafts.restored;
  drafts.set("a", { input: "", attachments: ["one", "two"] });
  drafts.set("b", { input: "", attachments: ["three"] });
  drafts.delete("a");
  await drafts.restored;
  assert.deepEqual(freed, ["one", "two"]);
});

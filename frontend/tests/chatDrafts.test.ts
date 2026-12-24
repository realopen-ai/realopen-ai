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

import test from "node:test";
import assert from "node:assert/strict";
import {
  captureTemporaryTree,
  editTemporaryPrompt,
  selectTemporaryBranch,
  temporaryMessagesForSave,
} from "../src/lib/temporaryChatBranches.ts";
import type { Conversation, Message } from "../src/store/chatStore.ts";

const msg = (id: string, role: Message["role"], content = id): Message => ({
  id,
  role,
  content,
  isStreaming: false,
  createdAt: 1,
});
const chat = (messages: Message[]): Conversation => ({
  id: "temp",
  temporary: true,
  title: "Temporary",
  model: "default",
  messages,
  createdAt: 1,
  updatedAt: 1,
  pinned: false,
  archived: false,
  pinnedAt: null,
  archivedAt: null,
});
const apply = (
  conversation: Conversation,
  next: ReturnType<typeof editTemporaryPrompt>,
): Conversation => ({ ...conversation, ...next });

test("editing keeps the original exchange and followups in memory", () => {
  const original = chat([
    msg("u1", "user"),
    msg("a1", "assistant"),
    msg("u2", "user"),
    msg("a2", "assistant"),
  ]);
  const edited = apply(
    original,
    editTemporaryPrompt(original, "u1", "edited", "ub", 2),
  );
  assert.deepEqual(
    edited.messages.map((m) => m.content),
    ["edited"],
  );
  const restored = selectTemporaryBranch(edited, "ub", "u1");
  assert.deepEqual(
    restored.messages.map((m) => m.id),
    ["u1", "a1", "u2", "a2"],
  );
  assert.deepEqual(
    original.messages.map((m) => m.id),
    ["u1", "a1", "u2", "a2"],
  );
  assert.equal(edited.messages[0].promptVersions?.length, 2);
});

test("nested branch selections survive switching the root prompt", () => {
  let c = chat([
    msg("u1", "user"),
    msg("a1", "assistant"),
    msg("u2", "user"),
    msg("a2", "assistant"),
  ]);
  c = apply(c, editTemporaryPrompt(c, "u2", "nested", "u2b", 2));
  c = { ...c, messages: [...c.messages, msg("a2b", "assistant")] };
  c = apply(c, editTemporaryPrompt(c, "u1", "other root", "u1b", 3));
  c = { ...c, messages: [...c.messages, msg("a1b", "assistant")] };
  c = apply(c, selectTemporaryBranch(c, "u1b", "u1"));
  assert.deepEqual(
    c.messages.map((m) => m.id),
    ["u1", "a1", "u2b", "a2b"],
  );
  c = apply(c, selectTemporaryBranch(c, "u2b", "u2"));
  assert.deepEqual(
    c.messages.map((m) => m.id),
    ["u1", "a1", "u2", "a2"],
  );
  c = apply(c, selectTemporaryBranch(c, "u1", "u1b"));
  assert.deepEqual(
    c.messages.map((m) => m.id),
    ["u1b", "a1b"],
  );
});

test("attachment lineage and file references survive repeated edits", () => {
  const file = new File(["image"], "source.png");
  let c = chat([
    { ...msg("u", "user"), hasImage: true, localImageFiles: [file] },
    msg("a", "assistant"),
  ]);
  c = apply(c, editTemporaryPrompt(c, "u", "first edit", "ub", 2));
  c = apply(c, editTemporaryPrompt(c, "ub", "second edit", "uc", 3));
  assert.equal(c.messages[0].attachmentSourceMessageId, "u");
  assert.equal(c.messages[0].localImageFiles?.[0], file);
  assert.equal(c.messages[0].promptVersions?.length, 3);
});

test("save includes inactive nodes with parents before children and independent branch tips", () => {
  let c = chat([msg("u", "user"), msg("a", "assistant")]);
  c = apply(c, editTemporaryPrompt(c, "u", "edited", "ub", 2));
  c = { ...c, messages: [...c.messages, msg("ab", "assistant")] };
  const nodes = temporaryMessagesForSave(c);
  assert.deepEqual(
    nodes.map((m) => m.id),
    ["u", "a", "ub", "ab"],
  );
  assert.equal(nodes.find((m) => m.id === "u")?.branchLeafMessageId, "a");
  assert.equal(nodes.find((m) => m.id === "ub")?.branchLeafMessageId, "ab");
  assert.equal(nodes.find((m) => m.id === "ab")?.parentMessageId, "ub");
  assert.equal(nodes.find((m) => m.id === "ub")?.parentMessageId, null);
});

test("live response versions are captured without overwriting a hidden branch", () => {
  const first = msg("a", "assistant", "first");
  let c = chat([
    msg("u", "user"),
    {
      ...first,
      responseVersions: [first, { ...first, content: "second" }],
      responseVersionIndex: 0,
    },
  ]);
  c = apply(c, editTemporaryPrompt(c, "u", "edited", "ub", 2));
  c = {
    ...c,
    messages: [...c.messages, msg("ab", "assistant", "new branch answer")],
  };
  c = apply(c, selectTemporaryBranch(c, "ub", "u"));
  assert.equal(c.messages[1].responseVersionIndex, 0);
  assert.deepEqual(
    c.messages[1].responseVersions?.map((m) => m.content),
    ["first", "second"],
  );
  assert.equal(c.temporaryMessageTree?.ab.content, "new branch answer");
});

test("unrelated targets, unchanged edits, and broken trees are rejected", () => {
  const c = chat([msg("u", "user"), msg("a", "assistant"), msg("u2", "user")]);
  assert.throws(() => editTemporaryPrompt(c, "u", "u", "ub", 2));
  assert.throws(() => editTemporaryPrompt(c, "u", " ", "ub", 2));
  assert.throws(() => selectTemporaryBranch(c, "u", "u2"));
  assert.throws(() => selectTemporaryBranch(c, "u", "missing"));
  const broken = {
    ...c,
    temporaryMessageTree: {
      hidden: { ...msg("hidden", "user"), parentMessageId: "missing" },
    },
  };
  assert.throws(() => temporaryMessagesForSave(broken));
  assert.equal(Object.keys(captureTemporaryTree(c)).length, 3);
});

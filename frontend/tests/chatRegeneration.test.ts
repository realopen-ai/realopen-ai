import test from "node:test";
import assert from "node:assert/strict";
import {
  filesNeverArrived,
  regenerationHistory,
  retryPlan,
} from "../src/lib/chatRegeneration.ts";

const messages = [
  { id: "user-1", role: "user", content: "hi" },
  { id: "assistant-1", role: "assistant", content: "first answer" },
  { id: "user-2", role: "user", content: "hi" },
  { id: "assistant-2", role: "assistant", content: "second answer" },
];

test("regeneration includes the user exactly once and excludes the answer and followups", () => {
  assert.deepEqual(regenerationHistory(messages, "assistant-1"), [messages[0]]);
  assert.equal(messages.length, 4);
});
test("legitimate repeated user messages remain separate turns", () => {
  assert.deepEqual(
    regenerationHistory(messages, "assistant-2"),
    messages.slice(0, 3),
  );
});
test("invalid or orphaned response targets cannot be regenerated", () => {
  assert.equal(regenerationHistory(messages, "missing"), null);
  assert.equal(regenerationHistory(messages, "user-2"), null);
  assert.equal(regenerationHistory(messages.slice(1), "assistant-1"), null);
});

test("a retry depends on what the server has", () => {
  // Everything saved, under other ids than on screen.
  const saved = messages.map((m) => ({ ...m, id: `db-${m.id}` }));
  assert.deepEqual(retryPlan(messages, saved, 3), {
    regenerateMessageId: "db-assistant-2",
  });
  // The question was saved, its answer was not.
  assert.deepEqual(retryPlan(messages, saved.slice(0, 3), 3), {
    reuseUserMessageId: "db-user-2",
  });
  // The question never arrived.
  assert.equal(retryPlan(messages, saved.slice(0, 2), 3), "send");
  assert.equal(retryPlan(messages, [], 1), "send");
});
test("a retry never replaces the answer of another question", () => {
  const shown = [
    { id: "u1", role: "user", content: "lost question" },
    { id: "a1", role: "assistant", content: "" },
    { id: "u2", role: "user", content: "next question" },
    { id: "a2", role: "assistant", content: "next answer" },
  ];
  assert.equal(retryPlan(shown, shown.slice(2), 1), "send");
});

test("files that a temporary chat never got are sent again", () => {
  const file = new File(["x"], "x.txt");
  const turn = (id: string, role: "user" | "assistant", rest = {}) => ({
    id,
    role,
    content: role === "user" ? "Read this" : "",
    isStreaming: false,
    createdAt: 0,
    ...rest,
  });
  const question = turn("q", "user", { localDocumentFiles: [file] });
  const answer = turn("a", "assistant", { completionStatus: "error" });
  const lost = (q = question, a = answer, rest = {}) =>
    filesNeverArrived({ messages: [q, a], ...rest }, 1);
  assert.equal(lost(), true);
  assert.equal(lost(turn("q", "user", { localImageFiles: [file] })), true);
  assert.equal(lost(turn("q", "user")), false);
  const read = [
    { filename: "x.txt", stage: "done", percent: 100, details: "" },
  ];
  assert.equal(lost({ ...question, digestProgress: read } as never), false);
  assert.equal(lost(question, { ...answer, content: "Half" }), false);
  assert.equal(lost(question, turn("a", "assistant")), false);
  assert.equal(
    lost(question, answer, { temporaryMessageTree: { q: question } }),
    false,
  );
  assert.equal(
    filesNeverArrived({ messages: [question, answer, turn("q2", "user")] }, 1),
    false,
  );
});

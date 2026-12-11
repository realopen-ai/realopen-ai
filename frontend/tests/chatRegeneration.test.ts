import test from "node:test";
import assert from "node:assert/strict";
import { regenerationHistory } from "../src/lib/chatRegeneration.ts";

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

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path: string) =>
  readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");

test("a chat that waits for permission says so elsewhere until it is answered", () => {
  const chat = read("components/chat/ChatArea.tsx");
  assert.match(
    chat,
    /approval\?\.status === "waiting"[\s\S]*?notifyApprovalWaiting\(/,
  );
  // Answered, stopped, failed and finished chats take the question back.
  assert.match(chat, /onDone: \(\) => \{\s+closeWaitingApprovals\(\)/);
  assert.match(
    chat,
    /finishInterruptedThinking = \(\) => \{\s+closeWaitingApprovals\(\)/,
  );
  assert.match(
    read("components/ui/ResponseCompletionToasts.tsx"),
    /detail\.waiting\s+\? undefined\s+: window\.setTimeout/,
  );
});

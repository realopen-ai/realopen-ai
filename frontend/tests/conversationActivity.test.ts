import assert from "node:assert/strict";
import test from "node:test";

import {
  isConversationStreaming,
  isWaitingForApproval,
} from "../src/lib/conversationActivity.ts";

test("detects text and voice assistant messages that are still streaming", () => {
  assert.equal(
    isConversationStreaming({
      messages: [
        {
          id: "assistant-text",
          role: "assistant",
          content: "",
          isStreaming: true,
          createdAt: 1,
        },
      ],
    }),
    true,
  );

  assert.equal(
    isConversationStreaming({
      messages: [
        {
          id: "assistant-voice",
          role: "assistant",
          content: "Hello",
          modality: "voice",
          isStreaming: true,
          createdAt: 2,
        },
      ],
    }),
    true,
  );
});

test("stops indicating activity after every message is finalized", () => {
  assert.equal(
    isConversationStreaming({
      messages: [
        {
          id: "assistant-done",
          role: "assistant",
          content: "Done",
          isStreaming: false,
          createdAt: 1,
        },
      ],
    }),
    false,
  );
});

test("a chat waits only while its question can be answered", () => {
  const chat = (isStreaming: boolean, status: string, approval?: string) =>
    ({
      messages: [
        {
          isStreaming,
          blocks: [
            { type: "text" },
            {
              type: "tool_call",
              toolCall: { status, approval: approval && { status: approval } },
            },
          ],
        },
      ],
    }) as never;
  assert.equal(isWaitingForApproval(chat(true, "running", "waiting")), true);
  assert.equal(isWaitingForApproval(chat(true, "running", "once")), false);
  assert.equal(isWaitingForApproval(chat(true, "running")), false);
  // Stopped or interrupted before it was answered.
  assert.equal(isWaitingForApproval(chat(false, "running", "waiting")), false);
});

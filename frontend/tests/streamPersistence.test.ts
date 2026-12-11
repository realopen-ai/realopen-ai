import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const streamApi = readFileSync(
  new URL("../src/api/stream.ts", import.meta.url),
  "utf8",
);
const chatArea = readFileSync(
  new URL("../src/components/chat/ChatArea.tsx", import.meta.url),
  "utf8",
);
const bubble = readFileSync(
  new URL("../src/components/chat/MessageBubble.tsx", import.meta.url),
  "utf8",
);

test("user stop targets the durable backend stream", () => {
  assert.match(
    streamApi,
    /chat\/stream\/\$\{encodeURIComponent\(conversationId\)\}\/stop/,
  );
  assert.match(streamApi, /callbacks\.onInterrupted\?\.\(\)/);
  assert.match(chatArea, /completionStatus: "interrupted"/);
});

test("reload reconnects to buffered SSE and rebuilds the live message", () => {
  assert.match(streamApi, /export (?:async )?function resumeChatStream/);
  assert.match(
    streamApi,
    /chat\/stream\/\$\{encodeURIComponent\(conversationId\)\}\/events/,
  );
  assert.match(chatArea, /resumeChatStream\(urlConvId/);
  assert.match(chatArea, /Keep the DB-persisted Markdown blocks/);
  assert.doesNotMatch(
    chatArea.slice(chatArea.indexOf("const resumedConversationsRef")),
    /content: "",\s*blocks: \[\],\s*deliverables: \[\]/,
  );
  assert.match(chatArea, /current\?\.model === "external" \? undefined/);
});

test("normal navigation after completion does not create a reconnect bubble", () => {
  assert.match(
    chatArea,
    /const hasStreamingAssistant = hydratedMessages\.some/,
  );
  assert.match(
    chatArea,
    /if \(!hasStreamingAssistant && latestHydratedMessage\?\.role !== "user"\)/,
  );
});

test("transport completion owns final controls and response duration", () => {
  assert.match(streamApi, /eventType === "response_duration"/);
  assert.match(chatArea, /onResponseDuration: \(durationSeconds: number\)/);
  assert.match(streamApi, /agent loop done; awaiting transport completion/);
  assert.doesNotMatch(
    streamApi,
    /if \(eventType === "done"\) \{[^}]*callbacks\.onDone\(\)/s,
  );
});

test("interrupted assistant messages render a durable badge", () => {
  assert.match(bubble, /message\.completionStatus === "interrupted"/);
  assert.match(bubble, /message\.interrupted/);
  assert.match(chatArea, /const finishInterruptedThinking = \(\) =>/);
  assert.match(
    chatArea,
    /onInterrupted: \(\) => \{\s*finishInterruptedThinking\(\)/,
  );
});

test("Lens matches stay attached to a hydrated and streamed tool call", async () => {
  const { persistedToolCallDetails } =
    await import("../src/store/toolCallPersistence.ts");
  const imageResults = [
    { id: "saved-image", filename: "screen.png", excerpt: "ERR_CONN_1042" },
  ];
  assert.deepEqual(persistedToolCallDetails({ imageResults }), {
    imageResults,
  });
});

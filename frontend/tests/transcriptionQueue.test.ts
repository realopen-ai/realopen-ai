import test from "node:test";
import assert from "node:assert/strict";
import { transcriptionQueue } from "../src/lib/transcriptionQueue.ts";
import { transcriptionClient } from "../src/api/transcriptionClient.ts";

test("transcription queue subscribers see connection failures and recover without cancelling backend jobs", async () => {
  const original = transcriptionClient.history;
  let calls = 0;
  transcriptionClient.history = async () => {
    calls++;
    throw new Error("Offline");
  };
  let notifications = 0;
  const before = transcriptionQueue.snapshot();
  const stop = transcriptionQueue.subscribe(() => notifications++);
  try {
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(transcriptionQueue.error(), "Offline");
    assert.notEqual(transcriptionQueue.snapshot(), before);
    assert.equal(notifications, 1);
    transcriptionClient.history = async () => [];
    await transcriptionQueue.refresh();
    assert.equal(transcriptionQueue.error(), "");
    assert.equal(notifications, 2);
    assert.equal(calls, 1);
  } finally {
    stop();
    transcriptionClient.history = original;
  }
});

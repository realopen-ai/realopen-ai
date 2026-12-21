import test from "node:test";
import assert from "node:assert/strict";
import { videoQueue } from "../src/lib/videoQueue.ts";
import { videoClient } from "../src/api/videoClient.ts";

test("queue subscribers see connection failures and recover without cancelling backend jobs", async () => {
  const original = videoClient.jobs;
  let calls = 0;
  videoClient.jobs = async () => {
    calls++;
    throw new Error("Offline");
  };
  let notifications = 0;
  const before = videoQueue.snapshot();
  const stop = videoQueue.subscribe(() => notifications++);
  try {
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(videoQueue.error(), "Offline");
    assert.notEqual(videoQueue.snapshot(), before);
    assert.equal(notifications, 1);
    videoClient.jobs = async () => [];
    await videoQueue.refresh();
    assert.equal(videoQueue.error(), "");
    assert.equal(notifications, 2);
    assert.equal(calls, 1);
  } finally {
    stop();
    videoClient.jobs = original;
  }
});

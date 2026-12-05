import test from "node:test";
import assert from "node:assert/strict";
import {
  parseTranscript,
  transcriptionClient as client,
  transcriptionPending,
} from "../src/api/transcriptionClient.ts";
const id = "12345678-1234-1234-1234-123456789abc";
const job = {
  id,
  name: "Local audio",
  created_at: "2026-12-04T00:00:00Z",
  state: "completed",
  message: "Ready",
  percent: 100,
  duration: 61,
  model: "asr",
  text: "Hello",
};
test("transcript parsing and safe export URLs reject untrusted ids and invalid states", () => {
  assert.equal(parseTranscript(job).text, "Hello");
  assert.equal(transcriptionPending({ ...job, state: "cancelling" }), true);
  assert.equal(transcriptionPending({ ...job, state: "completed" }), false);
  for (const patch of [
    { id: "../secret" },
    { state: "other" },
    { text: 5 },
    { duration: NaN },
    { percent: Infinity },
  ])
    assert.throws(() => parseTranscript({ ...job, ...patch }));
  assert.equal(
    client.exportUrl(id, "txt"),
    `/api/studio/transcripts/${id}/export?format=txt`,
  );
  assert.throws(() => client.exportUrl("../secret", "txt"));
});
test("transcription client forwards saved clip ids, edited text, and cancellation", async () => {
  const original = globalThis.fetch;
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    return new Response(JSON.stringify(job));
  };
  try {
    await client.create({ video_id: id });
    await client.save(id, "Edited العربية");
    await client.cancel(id);
    assert.deepEqual(JSON.parse(String(calls[0].init?.body)), { video_id: id });
    assert.deepEqual(JSON.parse(String(calls[1].init?.body)), {
      text: "Edited العربية",
    });
    assert.equal(calls[2].url, `/api/studio/transcripts/${id}/cancel`);
    await assert.rejects(() => client.create({ audio_id: "../secret" }));
  } finally {
    globalThis.fetch = original;
  }
});

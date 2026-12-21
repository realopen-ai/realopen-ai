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

test("subtitle response parsing rejects malformed cues and external previews", () => {
  const cues = [{ id: "one", start: 0, end: 1, text: "مرحبا" }];
  assert.equal(
    parseTranscript({
      ...job,
      subtitles: true,
      cues,
      preview_url: `/api/studio/transcripts/${id}/preview`,
    }).cues?.length,
    1,
  );
  for (const patch of [
    { cues: [{ ...cues[0], end: Infinity }] },
    { cues: [{ ...cues[0], text: 2 }] },
    { cues: [cues[0], cues[0]] },
    { preview_url: "https://evil.test/preview" },
  ])
    assert.throws(() => parseTranscript({ ...job, ...patch }));
  assert.equal(
    client.exportUrl(id, "srt"),
    `/api/studio/transcripts/${id}/export?format=srt`,
  );
  assert.equal(
    client.exportUrl(id, "vtt"),
    `/api/studio/transcripts/${id}/export?format=vtt`,
  );
});

test("subtitle generation reuses clips and saves cue edits through validated URLs", async () => {
  const original = globalThis.fetch;
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    return new Response(JSON.stringify(job));
  };
  try {
    await client.create({ video_id: id, subtitles: true });
    const cues = [{ id: "one", start: 0.5, end: 2, text: "edited" }];
    await client.saveCues(id, cues);
    await client.upload(new File(["audio"], "speech.wav"), true);
    assert.deepEqual(JSON.parse(String(calls[0].init?.body)), {
      video_id: id,
      subtitles: true,
    });
    assert.deepEqual(JSON.parse(String(calls[1].init?.body)), { cues });
    assert.equal(calls[2].url, "/api/studio/transcripts/upload?subtitles=true");
    await assert.rejects(() => client.saveCues("../secret", cues));
  } finally {
    globalThis.fetch = original;
  }
});

test("word alignment options reach saved clips and uploads", async () => {
  const original = globalThis.fetch;
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    return new Response(JSON.stringify(job));
  };
  try {
    await client.create({
      video_id: id,
      subtitles: true,
      timing_method: "aligned",
      alignment_language: "French",
    });
    await client.upload(new File(["audio"], "speech.wav"), true, {
      timing_method: "aligned",
      alignment_language: "English",
    });
    assert.equal(
      JSON.parse(String(calls[0].init?.body)).alignment_language,
      "French",
    );
    assert.equal(
      calls[1].url,
      "/api/studio/transcripts/upload?subtitles=true&timing_method=aligned&alignment_language=English",
    );
    assert.equal(
      parseTranscript({
        ...job,
        subtitle_timing: "mixed",
        alignment_warning: true,
      }).subtitle_timing,
      "mixed",
    );
    assert.throws(() =>
      parseTranscript({ ...job, subtitle_timing: "made-up" }),
    );
  } finally {
    globalThis.fetch = original;
  }
});

test("alignment installation requires an explicit complete event and handles split stream chunks", async () => {
  const original = globalThis.fetch;
  const messages: string[] = [];
  const encoder = new TextEncoder();
  globalThis.fetch = async () =>
    new Response(
      new ReadableStream({
        start(controller) {
          for (const chunk of [
            '{"event":"sta',
            'tus","message":"Preparing"}\n',
            '{"event":"done"}\n',
          ])
            controller.enqueue(encoder.encode(chunk));
          controller.close();
        },
      }),
    );
  try {
    await client.installAlignment((message) => messages.push(message));
    assert.deepEqual(messages, ["Preparing"]);
    globalThis.fetch = async () =>
      new Response('{"event":"status","message":"Installing"}\n');
    await assert.rejects(
      () => client.installAlignment(() => {}),
      /did not complete/,
    );
    globalThis.fetch = async () =>
      new Response('{"event":"error","message":"private traceback"}\n');
    await assert.rejects(
      () => client.installAlignment(() => {}),
      (error) =>
        error instanceof Error && !error.message.includes("private traceback"),
    );
  } finally {
    globalThis.fetch = original;
  }
});

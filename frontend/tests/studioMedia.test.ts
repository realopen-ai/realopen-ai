import test from "node:test";
import assert from "node:assert/strict";
import { StudioScheduler } from "../src/lib/studioScheduler.ts";
import { AudioQueue } from "../src/lib/audioQueue.ts";
import {
  audioClient,
  parseAudioClip,
  type AudioClip,
} from "../src/api/audioClient.ts";
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
const clip = (id = "00000000-0000-0000-0000-000000000001"): AudioClip => ({
  id,
  text: "Hello",
  voice: "mary",
  duration: 1,
  created_at: "2026-11-30T12:00:00Z",
  audio_url: `/api/studio/audio/${id}/audio`,
});

test("image and audio operations share one slot, including after failure", async () => {
  const scheduler = new StudioScheduler();
  const controller = new AbortController();
  const events: string[] = [];
  let finish!: () => void;
  const image = scheduler.run(() => {
    events.push("image");
    return new Promise<void>((resolve) => {
      finish = resolve;
    });
  }, controller.signal);
  const audio = scheduler.run(async () => {
    events.push("audio");
    throw new Error("failed audio");
  }, controller.signal);
  const caught = assert.rejects(audio, /failed audio/);
  const next = scheduler.run(async () => {
    events.push("next image");
  }, controller.signal);
  await tick();
  assert.deepEqual(events, ["image"]);
  finish();
  await Promise.all([image, caught, next]);
  assert.deepEqual(events, ["image", "audio", "next image"]);
});

test("cancelling queued audio is immediate and does not overlap or cancel active image work", async () => {
  const scheduler = new StudioScheduler();
  let finish!: () => void;
  const image = scheduler.run(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
    new AbortController().signal,
  );
  await tick();
  const controller = new AbortController();
  const audio = scheduler.run(
    async () => assert.fail("Cancelled audio must not start"),
    controller.signal,
  );
  controller.abort();
  await assert.rejects(audio, { name: "AbortError" });
  let nextStarted = false;
  const next = scheduler.run(async () => {
    nextStarted = true;
  }, new AbortController().signal);
  await tick();
  assert.equal(nextStarted, false);
  finish();
  await Promise.all([image, next]);
  assert.equal(nextStarted, true);
});

test("active cancellation waits for request cleanup before the next media job", async () => {
  const scheduler = new StudioScheduler();
  const controller = new AbortController();
  let finish!: () => void;
  const first = scheduler.run(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
    controller.signal,
  );
  await tick();
  controller.abort();
  let started = false;
  const next = scheduler.run(async () => {
    started = true;
  }, new AbortController().signal);
  await tick();
  assert.equal(started, false);
  finish();
  await Promise.all([first, next]);
});

test("audio requests snapshot voice and script, preserve successes, and continue after failure", async () => {
  const calls: {
    input: { text: string; voice: string };
    resolve: (value: AudioClip) => void;
    reject: (error: Error) => void;
  }[] = [];
  const queue = new AudioQueue(
    (input) =>
      new Promise((resolve, reject) => calls.push({ input, resolve, reject })),
    new StudioScheduler(),
  );
  const draft = { text: "first", voice: "mary" };
  queue.enqueue(draft);
  draft.text = "changed";
  draft.voice = "alba";
  queue.enqueue(draft);
  queue.enqueue({ text: "third", voice: "mary" });
  await tick();
  assert.equal(calls[0].input.text, "first");
  assert.equal(calls[0].input.voice, "mary");
  calls[0].resolve(clip());
  await tick();
  calls[1].reject(new Error("Synthesis failed"));
  await tick();
  calls[2].resolve(clip("00000000-0000-0000-0000-000000000003"));
  await tick();
  assert.deepEqual(
    queue.snapshot().map((job) => job.state),
    ["completed", "failed", "completed"],
  );
  queue.cancel(queue.snapshot()[0].id);
  assert.equal(queue.snapshot()[0].state, "completed");
});

test("audio client validates stored URLs and sends per-request voices without changing settings", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/studio/audio");
    assert.deepEqual(JSON.parse(String(init?.body)), {
      text: "Hello",
      voice: "mary",
    });
    return new Response(JSON.stringify(clip()));
  };
  try {
    assert.equal(
      (
        await audioClient.generate(
          { text: "Hello", voice: "mary" },
          new AbortController().signal,
        )
      ).voice,
      "mary",
    );
  } finally {
    globalThis.fetch = original;
  }
  for (const value of [
    {},
    { ...clip(), audio_url: "https://elsewhere/audio" },
    { ...clip(), duration: NaN },
  ])
    assert.throws(() => parseAudioClip(value), /Invalid/);
});

test("retry preserves script and voice and joins behind waiting jobs", async () => {
  const calls: {
    input: { text: string; voice: string };
    resolve: (clip: AudioClip) => void;
    reject: (reason: Error) => void;
  }[] = [];
  const queue = new AudioQueue(
    (input) =>
      new Promise((resolve, reject) => calls.push({ input, resolve, reject })),
    new StudioScheduler(),
  );
  queue.enqueue({ text: "Retry me", voice: "anna" }, "Anna");
  await tick();
  calls[0].reject(new Error("Try later"));
  await tick();
  const failed = queue.snapshot()[0];
  assert.equal(failed.state, "failed");
  assert.ok(failed.started);
  assert.ok(failed.finished);
  queue.enqueue({ text: "Second", voice: "mary" }, "Mary");
  queue.enqueue({ text: "Third", voice: "alba" }, "Alba");
  queue.retry(failed.id);
  assert.deepEqual(
    queue.snapshot().map((job) => job.input.text),
    ["Second", "Third", "Retry me"],
  );
  assert.equal(queue.snapshot()[2].error, undefined);
  assert.equal(queue.snapshot()[2].started, undefined);
  queue.retry(failed.id);
  await tick();
  calls[1].resolve(clip());
  await tick();
  calls[2].resolve(clip());
  await tick();
  assert.deepEqual(calls[3].input, { text: "Retry me", voice: "anna" });
  calls[3].resolve(clip());
  await tick();
  assert.equal(queue.snapshot().length, 3);
  assert.equal(queue.snapshot()[2].voiceName, "Anna");
  assert.equal(queue.snapshot()[2].state, "completed");
});

test("audio cancellation holds the inference slot until request cleanup", async () => {
  let finishCancellation!: () => void;
  let signal!: AbortSignal;
  let requests = 0;
  const queue = new AudioQueue((_input, currentSignal) => {
    requests++;
    signal = currentSignal;
    return new Promise((_resolve, reject) => {
      finishCancellation = () =>
        reject(new DOMException("Cancelled", "AbortError"));
    });
  }, new StudioScheduler());
  queue.enqueue({ text: "First", voice: "anna" });
  queue.enqueue({ text: "Second", voice: "mary" });
  await tick();
  queue.cancel(queue.snapshot()[0].id);
  assert.equal(signal.aborted, true);
  assert.equal(queue.snapshot()[0].state, "cancelling");
  queue.clearFinished();
  await tick();
  assert.equal(requests, 1);
  finishCancellation();
  await tick();
  assert.equal(queue.snapshot()[0].state, "cancelled");
  assert.equal(requests, 2);
  queue.cancel(queue.snapshot()[1].id);
  finishCancellation();
  await tick();
});

test("waiting cancellation and queue limits preserve retryable jobs", async () => {
  const scheduler = new StudioScheduler();
  let release!: () => void;
  const image = scheduler.run(
    () =>
      new Promise<void>((resolve) => {
        release = resolve;
      }),
    new AbortController().signal,
  );
  const calls: string[] = [];
  const queue = new AudioQueue(async (input) => {
    calls.push(input.text);
    return clip();
  }, scheduler);
  queue.enqueue({ text: "Cancelled", voice: "anna" });
  const id = queue.snapshot()[0].id;
  queue.cancel(id);
  await tick();
  assert.equal(queue.snapshot()[0].state, "cancelled");
  for (let index = 0; index < 12; index++)
    queue.enqueue({ text: `Job ${index}`, voice: "mary" });
  assert.throws(() => queue.retry(id), /full/);
  assert.equal(queue.snapshot()[0].state, "cancelled");
  queue.cancel(queue.snapshot()[1].id);
  await tick();
  queue.retry(id);
  assert.equal(queue.snapshot().at(-1)?.id, id);
  release();
  await image;
  await tick();
  assert.equal(calls.includes("Job 0"), false);
  assert.equal(calls.at(-1), "Cancelled");
});

test("audio exports validate available formats and keep requests separate from generation", async () => {
  const { parseAudioExportCapabilities } =
    await import("../src/api/audioClient.ts");
  const capabilities = {
    ffmpeg_available: true,
    formats: [
      { id: "wav", available: true },
      { id: "mp3", available: true },
      { id: "flac", available: false },
    ],
  };
  assert.deepEqual(parseAudioExportCapabilities(capabilities), capabilities);
  for (const invalid of [
    {},
    { ...capabilities, formats: [{ id: "mp3", available: true }] },
    {
      ...capabilities,
      formats: [
        ...capabilities.formats.slice(0, 2),
        { id: "mp3", available: true },
      ],
    },
  ])
    assert.throws(() => parseAudioExportCapabilities(invalid), /Invalid/);
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    assert.equal(url, `/api/studio/audio/${clip().id}/export?format=mp3`);
    assert.ok(init?.signal);
    return new Response("encoded", {
      headers: { "Content-Disposition": 'attachment; filename="hello.mp3"' },
    });
  };
  try {
    const result = await audioClient.export(
      clip().id,
      "mp3",
      new AbortController().signal,
    );
    assert.equal(result.filename, "hello.mp3");
    assert.equal(await result.blob.text(), "encoded");
    const name = "été-مرحبا-1a2b.mp3";
    globalThis.fetch = async () =>
      new Response("encoded", {
        headers: {
          "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}`,
        },
      });
    const named = await audioClient.export(
      clip().id,
      "mp3",
      new AbortController().signal,
    );
    assert.equal(named.filename, name);
  } finally {
    globalThis.fetch = original;
  }
});

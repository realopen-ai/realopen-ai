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

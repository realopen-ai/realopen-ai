import test from "node:test";
import assert from "node:assert/strict";
import { ConverterBatch, BATCH_LIMIT } from "../src/lib/converterBatch.ts";
import {
  converterClient,
  type ConverterSource,
  type ConverterResult,
  type ConvertOptions,
} from "../src/api/converterClient.ts";
import { StudioScheduler } from "../src/lib/studioScheduler.ts";
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
const options: ConvertOptions = {
  format: "png",
  quality: "balanced",
  max_edge: 0,
  bitrate: 192,
  fps: 12,
  gif_seconds: 10,
};
function source(
  index: number,
  kind: "image" | "audio" = "image",
): ConverterSource {
  return {
    id: `00000000-0000-0000-0000-${String(index).padStart(12, "0")}`,
    name: `${index}.png`,
    size: 3,
    kind,
    width: 32,
    height: 24,
    duration: 0,
    audio: kind === "audio",
  };
}
function result(id: string): ConverterResult {
  return {
    format: "png",
    filename: "image.png",
    size: 3,
    download_url: `/api/studio/converter/${id}/download`,
  };
}
function harness(scheduler = new StudioScheduler()) {
  const uploads: {
    file: File;
    signal: AbortSignal;
    resolve: (value: ConverterSource) => void;
    reject: (reason: Error) => void;
  }[] = [];
  const conversions: {
    id: string;
    options: ConvertOptions;
    signal: AbortSignal;
    resolve: (value: ConverterResult) => void;
    reject: (reason: Error) => void;
  }[] = [];
  const removed: string[] = [],
    revoked: string[] = [];
  const queue = new ConverterBatch(
    {
      ...converterClient,
      upload: (file, signal) =>
        new Promise((resolve, reject) =>
          uploads.push({ file, signal, resolve, reject }),
        ),
      convert: (id, options, _progress, signal) =>
        new Promise((resolve, reject) =>
          conversions.push({ id, options, signal, resolve, reject }),
        ),
      remove: async (id) => {
        removed.push(id);
      },
    },
    scheduler,
    {
      create: (file) => `blob:${file.name}`,
      revoke: (url) => revoked.push(url),
    },
  );
  return { queue, uploads, conversions, removed, revoked };
}
const file = (name: string) => new File(["abc"], name);

test("batch uploads sequentially, isolates failures, and converts compatible files with snapshotted settings", async () => {
  const h = harness();
  h.queue.add(
    [file("one.png"), file("bad.bin"), file("three.png"), file("audio.wav")],
    100,
  );
  assert.equal(h.uploads.length, 1);
  h.uploads[0].resolve(source(1));
  await tick();
  h.uploads[1].reject(new Error("Unsupported media"));
  await tick();
  h.uploads[2].resolve(source(3));
  await tick();
  h.uploads[3].resolve(source(4, "audio"));
  await tick();
  const chosen = { ...options };
  h.queue.enqueueReady(chosen, "image");
  chosen.quality = "high";
  await tick();
  assert.equal(h.conversions.length, 1);
  assert.equal(h.conversions[0].options.quality, "balanced");
  h.conversions[0].reject(new Error("Conversion failed"));
  await tick();
  assert.equal(h.conversions.length, 2);
  h.conversions[1].resolve(result(source(3).id));
  await tick();
  assert.deepEqual(
    h.queue.snapshot().map((job) => job.state),
    ["failed", "failed", "completed", "ready"],
  );
  assert.equal(h.queue.snapshot()[3].options, undefined);
});

test("retries join behind queued conversions and keep their original options", async () => {
  const h = harness();
  h.queue.add([file("one"), file("two")], 100);
  h.uploads[0].resolve(source(1));
  await tick();
  h.uploads[1].resolve(source(2));
  await tick();
  h.queue.enqueueReady({ ...options }, "image");
  await tick();
  h.conversions[0].reject(new Error("Retry"));
  await tick();
  const id = h.queue.snapshot()[0].id;
  h.queue.retry(id);
  h.queue.retry(id);
  assert.equal(h.queue.snapshot().at(-1)?.id, id);
  h.conversions[1].resolve(result(source(2).id));
  await tick();
  assert.equal(h.conversions[2].id, source(1).id);
  assert.deepEqual(h.conversions[2].options, options);
  h.conversions[2].resolve(result(source(1).id));
  await tick();
  assert.equal(h.conversions.length, 3);
});

test("cancellation holds active work until cleanup and never starts a cancelled waiting file", async () => {
  const h = harness();
  h.queue.add([file("one"), file("two"), file("three")], 100);
  for (let i = 0; i < 3; i++) {
    h.uploads[i].resolve(source(i + 1));
    await tick();
  }
  h.queue.enqueueReady(options, "image");
  await tick();
  const jobs = h.queue.snapshot();
  h.queue.cancel(jobs[0].id);
  h.queue.cancel(jobs[1].id);
  assert.equal(h.conversions[0].signal.aborted, true);
  assert.equal(h.queue.snapshot()[0].state, "cancelling");
  await tick();
  assert.equal(h.conversions.length, 1);
  h.conversions[0].reject(new DOMException("Aborted", "AbortError"));
  await tick();
  assert.equal(h.conversions[1].id, source(3).id);
  h.conversions[1].resolve(result(source(3).id));
  await tick();
  assert.deepEqual(
    h.queue.snapshot().map((job) => job.state),
    ["cancelled", "cancelled", "completed"],
  );
});

test("a batch waits for image generation without overlapping its inference slot", async () => {
  const scheduler = new StudioScheduler();
  let release!: () => void;
  const image = scheduler.run(
    () =>
      new Promise<void>((resolve) => {
        release = resolve;
      }),
    new AbortController().signal,
  );
  const h = harness(scheduler);
  h.queue.add([file("one")], 100);
  h.uploads[0].resolve(source(1));
  await tick();
  h.queue.enqueueReady(options, "image");
  await tick();
  assert.equal(h.conversions.length, 0);
  h.queue.cancel(h.queue.snapshot()[0].id);
  await tick();
  assert.equal(h.conversions.length, 0);
  release();
  await image;
  await tick();
  assert.equal(h.queue.snapshot()[0].state, "cancelled");
});

test("batch limits are atomic, invalid files stay isolated, and removing a file cleans its server files and preview", async () => {
  const h = harness();
  assert.throws(() =>
    h.queue.add(
      Array.from({ length: BATCH_LIMIT + 1 }, (_, i) => file(String(i))),
      100,
    ),
  );
  assert.equal(h.queue.snapshot().length, 0);
  h.queue.add([new File([], "empty"), file("valid")], 100);
  assert.equal(h.queue.snapshot()[0].state, "failed");
  assert.equal(h.uploads.length, 1);
  h.uploads[0].resolve(source(2));
  await tick();
  await h.queue.remove(h.queue.snapshot()[1].id);
  assert.deepEqual(h.removed, [source(2).id]);
  assert.deepEqual(h.revoked, ["blob:valid"]);
});

test("disposing cancels pending uploads without starting later jobs", async () => {
  const h = harness();
  h.queue.add([file("one"), file("two")], 100);
  h.queue.dispose();
  assert.equal(h.uploads[0].signal.aborted, true);
  h.uploads[0].reject(new DOMException("Aborted", "AbortError"));
  await tick();
  assert.equal(h.uploads.length, 1);
  assert.deepEqual(
    h.queue.snapshot().map((job) => job.state),
    ["cancelled", "cancelled"],
  );
});

test("ZIP client posts only validated unique identifiers and rejects unexpected response types", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/studio/converter/archive");
    assert.deepEqual(JSON.parse(String(init?.body)), { ids: [source(1).id] });
    return new Response("zip", {
      headers: { "content-type": "application/zip" },
    });
  };
  try {
    const blob = await converterClient.archive(
      [source(1).id],
      new AbortController().signal,
    );
    assert.equal(await blob.text(), "zip");
    for (const ids of [[], ["../../file"], [source(1).id, source(1).id]])
      await assert.rejects(
        converterClient.archive(ids, new AbortController().signal),
      );
    globalThis.fetch = async () =>
      new Response("error", { headers: { "content-type": "text/html" } });
    await assert.rejects(
      converterClient.archive([source(1).id], new AbortController().signal),
    );
  } finally {
    globalThis.fetch = original;
  }
});

test("a file cannot be requeued while its server results are being removed", async () => {
  let finishRemove!: () => void;
  let conversions = 0;
  const queue = new ConverterBatch(
    {
      ...converterClient,
      upload: async () => source(1),
      convert: async () => {
        conversions++;
        return result(source(1).id);
      },
      remove: () =>
        new Promise<void>((resolve) => {
          finishRemove = resolve;
        }),
    },
    new StudioScheduler(),
    { create: () => "blob:test", revoke: () => {} },
  );
  queue.add([file("one")], 100);
  await tick();
  const id = queue.snapshot()[0].id;
  const removing = queue.remove(id);
  assert.equal(queue.snapshot()[0].removing, true);
  queue.enqueue(id, options, "image");
  queue.enqueueReady(options, "image");
  await tick();
  assert.equal(conversions, 0);
  finishRemove();
  await removing;
  assert.equal(queue.snapshot().length, 0);
});

test("batch conversion snapshots trim ranges independently from later edits", async () => {
  const h = harness();
  h.queue.add([file("one.wav")], 100);
  h.uploads[0].resolve(source(1, "audio"));
  await tick();
  const chosen = {
    ...options,
    format: "wav" as const,
    trim_start: 1.25,
    trim_end: 2.75,
  };
  h.queue.enqueueReady(chosen, "audio");
  chosen.trim_start = 9;
  await tick();
  assert.equal(h.conversions[0].options.trim_start, 1.25);
  assert.equal(h.conversions[0].options.trim_end, 2.75);
  h.conversions[0].reject(new Error("Retry"));
  await tick();
  h.queue.retry(h.queue.snapshot()[0].id);
  await tick();
  assert.equal(h.conversions[1].options.trim_start, 1.25);
  h.conversions[1].resolve(result(source(1).id));
  await tick();
});

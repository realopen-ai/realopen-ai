import test from "node:test";
import assert from "node:assert/strict";
import { ImageQueue, QUEUE_LIMIT } from "../src/lib/imageQueue.ts";
import type {
  GenerationInput,
  ImageGeneration,
  ImageEvent,
} from "../src/api/imagesClient.ts";
const input = (): GenerationInput => ({
  prompt: "A red mug",
  model: "test",
  seed: 42,
  options: { width: 768, height: 768, steps: 9, upscaler: "span" },
});
const result = (id: string) => ({ id, prompt: "A red mug" }) as ImageGeneration;
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
function harness() {
  const calls: {
    request: GenerationInput;
    signal: AbortSignal;
    event: (event: ImageEvent) => void;
    resolve: (value: ImageGeneration) => void;
    reject: (error: Error) => void;
  }[] = [];
  const queue = new ImageQueue(
    (request, event, signal) =>
      new Promise((resolve, reject) =>
        calls.push({ request, event, signal, resolve, reject }),
      ),
  );
  return { queue, calls };
}
test("batches run sequentially, snapshot all inputs, and use distinct fixed seeds", async () => {
  const { queue, calls } = harness();
  const request = {
    ...input(),
    source_image: "original source",
    mask_image: "original mask",
    strength: 0.8,
  };
  queue.enqueue(request, 3);
  request.prompt = "edited later";
  request.options.width = 512;
  request.source_image = "different source";
  request.mask_image = "different mask";
  assert.equal(calls.length, 1);
  calls[0].event({
    event: "progress",
    completed: 2,
    total: 9,
    stage: "Generating",
  });
  assert.equal(queue.snapshot()[0].done, 2);
  for (let index = 0; index < 3; index++) {
    assert.equal(calls.length, index + 1);
    assert.equal(calls[index].request.seed, 42 + index);
    assert.equal(calls[index].request.prompt, "A red mug");
    assert.equal(calls[index].request.options.width, 768);
    assert.equal(calls[index].request.source_image, "original source");
    assert.equal(calls[index].request.mask_image, "original mask");
    calls[index].resolve(result(String(index)));
    await tick();
  }
  assert.ok(
    queue.snapshot().every((job) => job.state === "completed" && !job.input),
  );
});
test("a failure keeps completed results and continues with the next job", async () => {
  const { queue, calls } = harness();
  queue.enqueue(input(), 3);
  calls[0].resolve(result("first"));
  await tick();
  calls[1].reject(new Error("Not enough memory"));
  await tick();
  assert.equal(calls.length, 3);
  calls[2].resolve(result("last"));
  await tick();
  assert.deepEqual(
    queue.snapshot().map((job) => job.state),
    ["completed", "failed", "completed"],
  );
  assert.equal(queue.snapshot()[0].result?.id, "first");
  assert.equal(queue.snapshot()[1].message, "Not enough memory");
});
test("cancelled waiting jobs never start; active cancellation waits for request settlement", async () => {
  const { queue, calls } = harness();
  queue.enqueue(input(), 3);
  queue.cancel(queue.snapshot()[1].id);
  queue.cancel(queue.snapshot()[0].id);
  assert.ok(calls[0].signal.aborted);
  assert.equal(queue.snapshot()[0].state, "cancelling");
  assert.equal(calls.length, 1);
  calls[0].event({ event: "progress", completed: 8, total: 9 });
  assert.equal(queue.snapshot()[0].done, 0);
  calls[0].reject(new DOMException("Aborted", "AbortError"));
  await tick();
  assert.equal(calls.length, 2);
  calls[1].resolve(result("third"));
  await tick();
  assert.deepEqual(
    queue.snapshot().map((job) => job.state),
    ["cancelled", "cancelled", "completed"],
  );
});
test("queue capacity and batch bounds reject atomically", () => {
  const { queue } = harness();
  for (let index = 0; index < QUEUE_LIMIT / 4; index++)
    queue.enqueue(input(), 4);
  const before = queue.snapshot();
  assert.throws(() => queue.enqueue(input(), 2), /full/);
  for (const count of [0, 5, NaN, 1.5])
    assert.throws(() => queue.enqueue(input(), count), /1–4/);
  assert.equal(queue.snapshot(), before);
});
test("random seeds remain random and fixed seeds wrap safely", async () => {
  const { queue, calls } = harness();
  queue.enqueue({ ...input(), seed: 4294967295 }, 2);
  calls[0].resolve(result("one"));
  await tick();
  assert.equal(calls[1].request.seed, 0);
  calls[1].resolve(result("two"));
  await tick();
  queue.enqueue({ ...input(), seed: null }, 2);
  assert.equal(calls[2].request.seed, null);
  calls[2].resolve(result("three"));
  await tick();
  assert.equal(calls[3].request.seed, null);
  calls[3].resolve(result("four"));
  await tick();
});
test("clear finished preserves pending jobs and subscriptions can disconnect", async () => {
  const { queue, calls } = harness();
  let notifications = 0;
  const unsubscribe = queue.subscribe(() => notifications++);
  queue.enqueue(input(), 2);
  calls[0].resolve(result("saved"));
  await tick();
  queue.clearFinished();
  assert.equal(queue.snapshot().length, 1);
  assert.equal(queue.snapshot()[0].state, "running");
  unsubscribe();
  const before = notifications;
  calls[1].resolve(result("other"));
  await tick();
  assert.equal(notifications, before);
});
test("a failed image can be tried again with the same settings", async () => {
  const { queue, calls } = harness();
  queue.enqueue({ ...input(), source_image: "source" }, 2);
  calls[0].reject(new Error("Failed to fetch"));
  await tick();
  const failed = queue.snapshot()[0];
  queue.retry(failed.id);
  queue.retry(failed.id);
  assert.deepEqual(
    queue.snapshot().map((job) => job.state),
    ["running", "waiting"],
  );
  assert.notEqual(queue.snapshot()[1].id, failed.id);
  calls[1].resolve(result("second"));
  await tick();
  assert.equal(calls[2].request.source_image, "source");
  assert.equal(calls[2].request.seed, 42);
  calls[2].resolve(result("first"));
  await tick();
  assert.ok(
    queue.snapshot().every((job) => job.state === "completed" && !job.input),
  );
});
test("only recent failures keep their settings, and cancelled ones do not", async () => {
  const { queue, calls } = harness();
  for (let index = 0; index < QUEUE_LIMIT + 2; index++) {
    queue.enqueue(input());
    calls[index].reject(new Error("Failed to fetch"));
    await tick();
  }
  const kept = queue.snapshot().filter((job) => job.input);
  assert.equal(kept.length, QUEUE_LIMIT);
  assert.equal(queue.snapshot()[0].input, undefined);
  queue.clearFinished();
  queue.enqueue(input());
  queue.cancel(queue.snapshot()[0].id);
  calls.at(-1)!.reject(new DOMException("Aborted", "AbortError"));
  await tick();
  assert.equal(queue.snapshot()[0].input, undefined);
  queue.retry(queue.snapshot()[0].id);
  assert.equal(queue.snapshot()[0].state, "cancelled");
});

import test from "node:test";
import assert from "node:assert/strict";
import { readImageEvents } from "../src/api/imagesClient.ts";
function saved(overrides: Record<string, unknown> = {}) {
  return {
    id: "saved",
    prompt: "A red mug",
    model: "local",
    seed: 42,
    width: 768,
    height: 768,
    elapsed_seconds: 1,
    created_at: "2026-11-28T12:00:00Z",
    image_url: "/api/images/generations/saved/image",
    original_url: "/api/images/generations/saved/image?variant=original",
    thumbnail_url: "/api/images/generations/saved/image?variant=thumbnail",
    ...overrides,
    parameters: {
      width: 768,
      height: 768,
      steps: 9,
      upscaler: "none",
      ...((overrides.parameters as object) ?? {}),
    },
  };
}
function stream(parts: string[]) {
  const data = new TextEncoder().encode(parts.join(""));
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < data.length; i += 7)
        controller.enqueue(data.slice(i, i + 7));
      controller.close();
    },
  });
}
test("direct image progress handles split UTF-8 chunks and restores saved result URLs", async () => {
  const events: string[] = [];
  const result = await readImageEvents(
    stream([
      '{"event":"status","message":"Créer une image"}\n',
      '{"event":"progress","completed":1,"total":9}\n',
      JSON.stringify({ event: "completed", generation: saved() }),
    ]),
    (event) => events.push(event.event),
  );
  assert.deepEqual(events, ["status", "progress", "completed"]);
  assert.equal(result.id, "saved");
  assert.equal(result.seed, 42);
});
test("worker errors and interrupted streams cannot be mistaken for saved generations", async () => {
  await assert.rejects(
    readImageEvents(
      stream(['{"event":"error","message":"GPU memory exhausted"}\n']),
      () => {},
    ),
    /GPU memory/,
  );
  await assert.rejects(
    readImageEvents(
      stream(['{"event":"progress","completed":1,"total":9}\n']),
      () => {},
    ),
    /before a result was saved/,
  );
});
test("malformed progress fails explicitly instead of inventing a result", async () => {
  await assert.rejects(readImageEvents(stream(["not json\n"]), () => {}));
});

test("prompt enhancement sends only the prompt and propagates cancellation", async () => {
  const { imagesClient } = await import("../src/api/imagesClient.ts");
  const originalFetch = globalThis.fetch;
  const controller = new AbortController();
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/images/enhance-prompt");
    assert.deepEqual(JSON.parse(String(init?.body)), {
      prompt: "A watercolor fox",
    });
    assert.equal(init?.signal, controller.signal);
    return new Response(
      JSON.stringify({
        prompt: "A red watercolor fox in snow",
        model: "local",
      }),
      { status: 200 },
    );
  };
  try {
    assert.equal(
      (await imagesClient.enhancePrompt("A watercolor fox", controller.signal))
        .model,
      "local",
    );
    globalThis.fetch = async (_url, init) => {
      assert.equal(init?.signal, controller.signal);
      throw new DOMException("Aborted", "AbortError");
    };
    controller.abort();
    await assert.rejects(
      imagesClient.enhancePrompt("A watercolor fox", controller.signal),
      { name: "AbortError" },
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("img2img client forwards the selected source and strength with clean generation options", async () => {
  const { imagesClient } = await import("../src/api/imagesClient.ts");
  const originalFetch = globalThis.fetch;
  const controller = new AbortController();
  globalThis.fetch = async (_url, init) => {
    const body = JSON.parse(String(init?.body));
    assert.equal(body.source_generation_id, "saved-id");
    assert.equal(body.source_variant, "source");
    assert.equal(body.strength, 0.65);
    assert.equal(body.options.strength, undefined);
    return new Response(
      JSON.stringify({
        event: "completed",
        generation: saved({
          id: "new-id",
          source_url: "/api/images/generations/new-id/image?variant=source",
          parameters: { mode: "img2img", strength: 0.65 },
        }),
      }) + "\n",
    );
  };
  try {
    const result = await imagesClient.generate(
      {
        prompt: "a watercolor house",
        model: "local",
        seed: 42,
        options: { width: 768, height: 768, steps: 9, upscaler: "span" },
        source_generation_id: "saved-id",
        source_variant: "source",
        strength: 0.65,
      },
      () => {},
      controller.signal,
    );
    assert.equal(result.parameters.mode, "img2img");
    assert.ok(result.source_url);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("inpainting requests retain source and mask selections for saved reruns", async () => {
  const { imagesClient } = await import("../src/api/imagesClient.ts");
  const original = globalThis.fetch;
  globalThis.fetch = async (_url, init) => {
    const body = JSON.parse(String(init?.body));
    assert.equal(body.source_generation_id, "saved-source");
    assert.equal(body.mask_generation_id, "saved-mask");
    assert.equal(body.source_variant, "source");
    return new Response(
      JSON.stringify({
        event: "completed",
        generation: saved({
          id: "new",
          parameters: { mode: "inpaint" },
          mask_url: "/api/images/generations/new/image?variant=mask",
        }),
      }) + "\n",
    );
  };
  try {
    const result = await imagesClient.generate(
      {
        prompt: "a blue bottle",
        model: "local",
        seed: 42,
        options: { width: 768, height: 768, steps: 9, upscaler: "none" },
        source_generation_id: "saved-source",
        source_variant: "source",
        mask_generation_id: "saved-mask",
        strength: 0.85,
      },
      () => {},
      new AbortController().signal,
    );
    assert.equal(result.parameters.mode, "inpaint");
    assert.ok(result.mask_url);
  } finally {
    globalThis.fetch = original;
  }
});

test("wrong-shape events and saved metadata fail before they reach Studio", async () => {
  for (const value of [
    { event: "completed", generation: {} },
    { event: "progress", completed: -1, total: 8 },
    { event: "status", message: {} },
    { event: "completed", generation: saved({ seed: -1 }) },
  ]) {
    let consumed = false;
    await assert.rejects(
      readImageEvents(stream([JSON.stringify(value)]), () => {
        consumed = true;
      }),
      /Invalid/,
    );
    assert.equal(consumed, false);
  }
});
test("abort cancels a pending reader and discards buffered completion", async () => {
  const controller = new AbortController();
  let cancelled = false;
  const pending = new ReadableStream<Uint8Array>({
    cancel() {
      cancelled = true;
    },
  });
  const result = readImageEvents(
    pending,
    () => assert.fail("No events after abort"),
    controller.signal,
  );
  controller.abort();
  await assert.rejects(result, { name: "AbortError" });
  assert.equal(cancelled, true);
  await assert.rejects(
    readImageEvents(
      stream([JSON.stringify({ event: "completed", generation: saved() })]),
      () => assert.fail(),
      controller.signal,
    ),
    { name: "AbortError" },
  );
});

import test from "node:test";
import assert from "node:assert/strict";
import { readImageEvents } from "../src/api/imagesClient.ts";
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
      '{"event":"completed","generation":{"id":"saved","image_url":"/api/images/generations/saved/image","seed":42}}',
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

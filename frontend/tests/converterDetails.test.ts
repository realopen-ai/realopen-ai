import test from "node:test";
import assert from "node:assert/strict";
import { parseSource } from "../src/api/converterClient.ts";

test("converter accepts only known kinds of hidden information", () => {
  const valid = {
    id: "00000000-0000-0000-0000-000000000001",
    name: "photo.jpg",
    size: 10,
    kind: "image",
    width: 4,
    height: 3,
    duration: 0,
    audio: false,
  };
  const details = [{ kind: "location", value: "10.5, -20.2" }];
  assert.deepEqual(parseSource({ ...valid, details }).details, details);
  assert.equal(parseSource(valid).details, undefined);
  for (const bad of [
    "x",
    [null],
    [{ kind: "other", value: "x" }],
    [{ kind: "date" }],
  ])
    assert.throws(() => parseSource({ ...valid, details: bad }));
});

import test from "node:test";
import assert from "node:assert/strict";
import {
  validVideoDuration,
  extensionMaximum,
  durationPresets,
} from "../src/lib/videoDuration.ts";

test("video duration presets and whole-second validation cover long requests", () => {
  assert.deepEqual([...durationPresets], [2, 5, 10, 15]);
  for (const value of [1, 2, 5, 10, 15, 30])
    assert.equal(validVideoDuration(value), true);
  for (const value of [0, 31, NaN, Infinity, 1.5])
    assert.equal(validVideoDuration(value), false);
  assert.equal(validVideoDuration(5, 2), false);
});
test("extension duration accounts for existing frames and the combined limit", () => {
  assert.equal(extensionMaximum(10), 20);
  assert.equal(extensionMaximum(49 / 24), 27);
  assert.equal(extensionMaximum(29.04), 0);
  assert.equal(extensionMaximum(30), 0);
  assert.equal(validVideoDuration(10, extensionMaximum(25)), false);
});

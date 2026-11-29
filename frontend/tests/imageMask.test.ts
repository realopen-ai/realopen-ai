import test from "node:test";
import assert from "node:assert/strict";
import { expandMaskPixels } from "../src/lib/imageMask.ts";

test("expansion shows exactly the square margin, clipped at canvas edges", () => {
  const input = new Uint8ClampedArray(7 * 5 * 4);
  input[(2 * 7 + 1) * 4] = 255;
  const output = expandMaskPixels(input, 7, 5, 2);
  for (let y = 0; y < 5; y++) {
    for (let x = 0; x < 7; x++) {
      assert.equal(output[(y * 7 + x) * 4], x <= 3 ? 255 : 0);
      assert.equal(output[(y * 7 + x) * 4 + 3], 255);
    }
  }
  assert.equal(input.filter((v) => v === 255).length, 1);
});

test("empty mask stays empty and radius zero retains the selection", () => {
  const empty = new Uint8ClampedArray(16);
  assert.equal(expandMaskPixels(empty, 2, 2, 1)[0], 0);
  empty[12] = 255;
  assert.equal(expandMaskPixels(empty, 2, 2, 0)[0], 0);
  assert.equal(expandMaskPixels(empty, 2, 2, 0)[12], 255);
  assert.throws(() => expandMaskPixels(empty, 2, 2, -1));
});

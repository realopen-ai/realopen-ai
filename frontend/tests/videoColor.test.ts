import test from "node:test";
import assert from "node:assert/strict";
import { colorFilter, neutralColor } from "../src/api/videoClient.ts";

test("the preview filter follows the order used by the export", () => {
  assert.equal(
    colorFilter({ brightness: 1.2, contrast: 0.8, saturation: 1.5 }),
    "brightness(1.2) contrast(0.8) saturate(1.5)",
  );
});

test("neutral or missing colors leave the preview unfiltered", () => {
  assert.equal(colorFilter(neutralColor), undefined);
  assert.equal(colorFilter(null), undefined);
  assert.equal(colorFilter(), undefined);
});

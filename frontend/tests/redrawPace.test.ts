import assert from "node:assert/strict";
import test from "node:test";
import { redrawDelay } from "../src/lib/redrawPace.ts";

test("text that is slow to draw is drawn less often, within limits", () => {
  assert.equal(redrawDelay(0), 50);
  assert.equal(redrawDelay(60), 300);
  assert.equal(redrawDelay(5000), 1000);
});

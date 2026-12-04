import test from "node:test";
import assert from "node:assert/strict";
import { canExtendVideo } from "../src/lib/videoContinuation.ts";
import type { VideoAsset } from "../src/api/videoClient.ts";
const asset = (changes: Partial<VideoAsset> = {}) =>
  ({
    origin: "generated",
    width: 1152,
    height: 720,
    audio: false,
    duration: 49 / 24,
    recipe: { model: "ltx:Lightricks/LTX-Video-2B-0.9.8", output: "720p" },
    ...changes,
  }) as VideoAsset;
test("uploaded, edited and generated clips can be extended within the budget", () => {
  assert.equal(canExtendVideo(asset()), true);
  for (const changes of [
    { origin: "upload" },
    { origin: "edit" },
    { audio: true },
    { width: 768 },
    { recipe: { model: "unknown" } },
  ])
    assert.equal(canExtendVideo(asset(changes as Partial<VideoAsset>)), true);
  for (const changes of [{ duration: NaN }, { duration: 0.5 }])
    assert.equal(canExtendVideo(asset(changes as Partial<VideoAsset>)), false);
});
test("continuation respects the combined duration budget", () => {
  assert.equal(canExtendVideo(asset({ duration: 28 }), 2), true);
  assert.equal(canExtendVideo(asset({ duration: 29 }), 2), false);
  assert.equal(canExtendVideo(asset({ duration: 29 }), 1), true);
  assert.equal(canExtendVideo(asset({ duration: 30 }), 1), false);
});

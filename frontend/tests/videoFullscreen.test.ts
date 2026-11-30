import test from "node:test";
import assert from "node:assert/strict";
import { toggleVideoFullscreen } from "../src/lib/videoFullscreen.ts";

test("fullscreen enters the custom player container and exits an existing fullscreen session", async () => {
  let entered = 0,
    exited = 0;
  const container = {
    requestFullscreen: async () => {
      entered++;
    },
  };
  const document = {
    fullscreenElement: null as unknown,
    exitFullscreen: async () => {
      exited++;
    },
  };
  await toggleVideoFullscreen(container, {}, document);
  assert.equal(entered, 1);
  document.fullscreenElement = container;
  await toggleVideoFullscreen(container, {}, document);
  assert.equal(exited, 1);
  assert.equal(entered, 1);
});

test("fullscreen falls back to the native video API when standard fullscreen is unavailable", async () => {
  let entered = 0;
  await toggleVideoFullscreen(
    {
      requestFullscreen: async () =>
        assert.fail("Standard fullscreen is disabled"),
    },
    {
      webkitEnterFullscreen: () => {
        entered++;
      },
    },
    {
      fullscreenEnabled: false,
      fullscreenElement: null,
      exitFullscreen: async () => {},
    },
  );
  assert.equal(entered, 1);
});

test("fullscreen errors remain recoverable without changing playback", async () => {
  const document = { fullscreenElement: null, exitFullscreen: async () => {} };
  await assert.rejects(toggleVideoFullscreen({}, {}, document), /unavailable/);
  await assert.rejects(
    toggleVideoFullscreen(
      {
        requestFullscreen: async () => {
          throw new Error("Denied");
        },
      },
      {},
      document,
    ),
    /Denied/,
  );
});

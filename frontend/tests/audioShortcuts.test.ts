import test from "node:test";
import assert from "node:assert/strict";
import { AudioPlayback } from "../src/lib/audioPlayback.ts";
import { handleAudioShortcut } from "../src/lib/audioShortcuts.ts";
class Media extends EventTarget {
  currentTime = 20;
  duration = 60;
  paused = true;
  ended = false;
  readyState = 1;
  volume = 0.5;
  muted = false;
  playbackRate = 1;
  async play() {
    this.paused = false;
    this.dispatchEvent(new Event("play"));
  }
  pause() {
    this.paused = true;
    this.dispatchEvent(new Event("pause"));
  }
}
function harness() {
  const media = new Media();
  const player = new AudioPlayback();
  player.attach(media);
  const context = {
    enabled: true,
    typing: false,
    modalOpen: false,
    nativeSpace: false,
  };
  function press(key: string, changes = {}) {
    let prevented = false;
    const event = {
      key,
      repeat: false,
      defaultPrevented: false,
      isComposing: false,
      ctrlKey: false,
      altKey: false,
      metaKey: false,
      preventDefault() {
        prevented = true;
      },
      ...changes,
    };
    const handled = handleAudioShortcut(event, player, context);
    return { prevented, handled };
  }
  return { media, player, context, press };
}
test("Space pauses and resumes; holding it does not repeatedly toggle", async () => {
  const { media, press } = harness();
  assert.deepEqual(press(" "), { prevented: true, handled: true });
  await Promise.resolve();
  assert.equal(media.paused, false);
  press(" ", { repeat: true });
  assert.equal(media.paused, false);
  press(" ");
  assert.equal(media.paused, true);
});
test("arrows skip ten seconds and adjust volume by five percent with bounds", () => {
  const { media, press } = harness();
  press("ArrowLeft");
  assert.equal(media.currentTime, 10);
  press("ArrowRight");
  assert.equal(media.currentTime, 20);
  press("ArrowUp");
  assert.equal(media.volume, 0.55);
  press("ArrowDown");
  assert.equal(media.volume, 0.5);
  for (let i = 0; i < 30; i++) press("ArrowUp", { repeat: true });
  assert.equal(media.volume, 1);
  for (let i = 0; i < 30; i++) press("ArrowDown", { repeat: true });
  assert.equal(media.volume, 0);
});
test("M toggles mute, ignores repeats, and volume up unmutes", () => {
  const { media, press } = harness();
  press("M");
  assert.ok(media.muted);
  press("m", { repeat: true });
  assert.ok(media.muted);
  press("m");
  assert.equal(media.muted, false);
  press("m");
  press("ArrowUp");
  assert.equal(media.muted, false);
  assert.equal(media.volume, 0.05);
});
test("typing, hidden pages, dialogs, modified shortcuts, and IME input remain untouched", () => {
  const { media, context, press } = harness();
  for (const flag of ["typing", "modalOpen"] as const) {
    context[flag] = true;
    for (const key of [" ", "ArrowLeft", "ArrowUp", "M"])
      assert.deepEqual(press(key), { prevented: false, handled: false });
    context[flag] = false;
  }
  context.enabled = false;
  assert.equal(press(" ").handled, false);
  context.enabled = true;
  for (const changes of [
    { ctrlKey: true },
    { metaKey: true },
    { altKey: true },
    { isComposing: true },
    { defaultPrevented: true },
  ])
    assert.equal(press("ArrowRight", changes).handled, false);
  assert.equal(media.currentTime, 20);
  assert.equal(media.paused, true);
  assert.equal(media.volume, 0.5);
});
test("focused buttons retain native Space activation without double toggles", () => {
  const { media, context, press } = harness();
  context.nativeSpace = true;
  assert.deepEqual(press(" "), { handled: false, prevented: false });
  assert.ok(media.paused);
  assert.equal(press("ArrowRight").handled, true);
  assert.equal(media.currentTime, 30);
  assert.equal(press("x").handled, false);
});

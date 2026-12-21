import test from "node:test";
import assert from "node:assert/strict";
import { AudioPlayback, audioTime } from "../src/lib/audioPlayback.ts";
class FakeAudio extends EventTarget {
  currentTime = 0;
  duration = 55.9;
  paused = true;
  ended = false;
  readyState = 1;
  volume = 1;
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
test("play, pause, seeking, ending, and replay stay synchronized with the media element", async () => {
  const audio = new FakeAudio();
  const player = new AudioPlayback();
  player.attach(audio);
  assert.equal(audio.paused, true);
  await player.toggle();
  assert.equal(player.snapshot().playing, true);
  player.seek(25);
  player.skip(-10);
  assert.equal(audio.currentTime, 15);
  player.skip(100);
  assert.equal(audio.currentTime, 55.9);
  await player.toggle();
  assert.equal(player.snapshot().playing, false);
  audio.currentTime = 55.9;
  audio.ended = true;
  audio.dispatchEvent(new Event("ended"));
  await player.toggle();
  assert.equal(audio.currentTime, 0);
  assert.equal(audioTime(55.9), "0:55");
  player.detach();
  assert.ok(audio.paused);
});
test("volume, mute, and playback speed affect playback without changing the source", () => {
  const audio = new FakeAudio();
  const player = new AudioPlayback();
  player.attach(audio);
  player.setVolume(0.4);
  assert.equal(audio.volume, 0.4);
  player.mute();
  assert.equal(audio.muted, true);
  player.mute();
  assert.equal(audio.muted, false);
  assert.equal(audio.volume, 0.4);
  player.setVolume(0);
  player.mute();
  assert.equal(audio.volume, 1);
  assert.equal(audio.muted, false);
  player.setRate(1.5);
  assert.equal(audio.playbackRate, 1.5);
  player.setRate(100);
  assert.equal(audio.playbackRate, 1.5);
  player.setVolume(NaN);
  assert.equal(audio.volume, 1);
});
test("loading metadata enables seeking and unknown durations never create invalid slider values", () => {
  const audio = new FakeAudio();
  audio.duration = NaN;
  audio.readyState = 0;
  const player = new AudioPlayback();
  player.attach(audio, 55.9);
  player.seek(10);
  assert.equal(audio.currentTime, 0);
  assert.equal(player.snapshot().duration, 55.9);
  audio.duration = 60;
  audio.readyState = 1;
  audio.dispatchEvent(new Event("loadedmetadata"));
  player.seek(100);
  assert.equal(audio.currentTime, 60);
  player.seek(-100);
  assert.equal(audio.currentTime, 0);
});
test("rejected playback becomes a recoverable UI error rather than an unhandled promise", async () => {
  const audio = new FakeAudio();
  audio.play = async () => {
    throw new Error("Cannot decode");
  };
  const player = new AudioPlayback();
  player.attach(audio);
  await player.toggle();
  assert.equal(player.snapshot().failed, true);
  assert.equal(player.snapshot().waiting, false);
  player.attach(new FakeAudio());
  assert.equal(player.snapshot().failed, false);
});
test("switching clips stops the previous clip and ignores its stale playback promise", async () => {
  const old = new FakeAudio();
  let reject!: (error: Error) => void;
  old.play = () =>
    new Promise<void>((_, fail) => {
      reject = fail;
    });
  const player = new AudioPlayback();
  player.attach(old);
  const pending = player.toggle();
  const current = new FakeAudio();
  player.attach(current);
  reject(new Error("Old clip failed"));
  await pending;
  assert.equal(old.paused, true);
  assert.equal(player.snapshot().failed, false);
  old.currentTime = 40;
  old.dispatchEvent(new Event("timeupdate"));
  assert.equal(player.snapshot().current, 0);
  await player.toggle();
  assert.equal(player.snapshot().playing, true);
});

test("skip uses the live playback position between timeupdate events", () => {
  const audio = new FakeAudio();
  const player = new AudioPlayback();
  player.attach(audio);
  audio.currentTime = 18; // Browser playback advanced before the next UI event.
  assert.equal(player.snapshot().current, 0);
  player.skip(10);
  assert.equal(audio.currentTime, 28);
  player.skip(-10);
  assert.equal(audio.currentTime, 18);
  player.skip(-100);
  assert.equal(audio.currentTime, 0);
  player.skip(100);
  assert.equal(audio.currentTime, 55.9);
});

test("segment previews seek within the range, stop at its end, and replay from the selected start", async () => {
  const audio = new FakeAudio();
  const player = new AudioPlayback();
  player.attach(audio);
  player.setRange(10, 20);
  assert.equal(audio.currentTime, 10);
  player.seek(0);
  assert.equal(audio.currentTime, 10);
  player.seek(100);
  assert.equal(audio.currentTime, 20);
  await player.toggle();
  assert.equal(audio.currentTime, 10);
  assert.equal(audio.paused, false);
  audio.currentTime = 20.1;
  audio.dispatchEvent(new Event("timeupdate"));
  assert.equal(audio.currentTime, 20);
  assert.equal(audio.paused, true);
  assert.equal(player.snapshot().playing, false);
  await player.toggle();
  assert.equal(audio.currentTime, 10);
  player.setRange(15, 18);
  assert.equal(audio.paused, true);
  assert.equal(audio.currentTime, 15);
  player.setRange(0, null);
  player.seek(40);
  assert.equal(audio.currentTime, 40);
  player.detach();
});

test("segment previews defer seeking until metadata and clamp ranges to the actual media length", async () => {
  const audio = new FakeAudio();
  audio.readyState = 0;
  const player = new AudioPlayback();
  player.attach(audio);
  player.setRange(5, 100);
  assert.equal(audio.currentTime, 0);
  audio.readyState = 1;
  audio.dispatchEvent(new Event("loadedmetadata"));
  assert.equal(audio.currentTime, 5);
  player.seek(100);
  assert.equal(audio.currentTime, audio.duration);
  player.setRange(60, null);
  await player.toggle();
  assert.equal(audio.paused, true);
  player.setRange(NaN, 10);
  player.setRange(-1, 10);
  assert.equal(audio.currentTime, audio.duration);
  player.detach();
});

test("segment end timers stop playback even without a timeupdate event", async (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const audio = new FakeAudio();
  audio.readyState = 4;
  const player = new AudioPlayback();
  player.attach(audio);
  player.setRange(1, 2);
  await player.toggle();
  audio.currentTime = 2;
  context.mock.timers.tick(1000);
  assert.equal(audio.paused, true);
  assert.equal(player.snapshot().playing, false);
  player.detach();
});

test("editing an out point previews its frame but Play restarts the whole selected segment", async () => {
  const audio = new FakeAudio();
  const player = new AudioPlayback();
  player.attach(audio);
  player.setRange(10, 20, 19.999);
  assert.equal(audio.currentTime, 19.999);
  assert.equal(audio.paused, true);
  await player.toggle();
  assert.equal(audio.currentTime, 10);
  player.setRange(10, 20, 18);
  assert.equal(audio.currentTime, 18);
  player.seek(15);
  await player.toggle();
  assert.equal(audio.currentTime, 15);
  player.detach();
});

test("the requested end frame is preserved while video metadata is loading", async () => {
  const audio = new FakeAudio();
  audio.readyState = 0;
  const player = new AudioPlayback();
  player.attach(audio);
  player.setRange(2, 4, 3.999);
  assert.equal(audio.currentTime, 0);
  audio.readyState = 1;
  audio.dispatchEvent(new Event("loadedmetadata"));
  assert.equal(audio.currentTime, 3.999);
  await player.toggle();
  assert.equal(audio.currentTime, 2);
  player.detach();
});

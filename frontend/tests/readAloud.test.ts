import { test } from "node:test";
import assert from "node:assert/strict";
import { ReadAloudPlayer } from "../src/voice/readAloud.ts";

test("flashcard local-only speech fails gracefully without browser speech fallback", async () => {
  const originalFetch = globalThis.fetch;
  let unavailable = 0;
  let finished = 0;
  globalThis.fetch = async () => new Response("unavailable", { status: 503 });
  try {
    const player = new ReadAloudPlayer();
    // No window/SpeechSynthesis API exists here: attempting fallback would throw.
    await player.play("Card", () => finished++, undefined, {
      localOnly: true,
      onUnavailable: () => unavailable++,
    });
    assert.equal(unavailable, 1);
    assert.equal(finished, 1);
    player.stop();
    assert.equal(finished, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("reading controls clamp seeks, pause/resume, change speed and close on end", async () => {
  const originalFetch = globalThis.fetch;
  const originalAudio = globalThis.Audio;
  let audio!: FakeAudio;
  let finished = 0;
  let paused = false;
  let state: any;
  class FakeAudio {
    src = "";
    currentTime = 3;
    duration = 12;
    playbackRate = 1;
    onended?: () => void;
    constructor() {
      audio = this;
    }
    play() {
      paused = false;
      return Promise.resolve();
    }
    pause() {
      paused = true;
    }
  }
  globalThis.Audio = FakeAudio as unknown as typeof Audio;
  globalThis.fetch = async () => new Response(new Blob(["wav"]));
  try {
    const player = new ReadAloudPlayer();
    await player.play(
      "Hello",
      () => finished++,
      (value) => {
        state = value;
      },
    );
    assert.equal(state.loading, false);
    assert.equal(state.canSeek, true);
    player.seek(-5);
    assert.equal(audio.currentTime, 0);
    player.seek(5);
    assert.equal(audio.currentTime, 5);
    player.seek(100);
    assert.equal(audio.currentTime, 12);
    await player.togglePause();
    assert.equal(paused, true);
    assert.equal(state.paused, true);
    await player.togglePause();
    assert.equal(state.paused, false);
    player.setSpeed(2);
    assert.equal(audio.playbackRate, 2);
    assert.equal(state.speed, 2);
    audio.onended?.();
    assert.equal(finished, 1);
    player.stop();
    assert.equal(finished, 1);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.Audio = originalAudio;
  }
});

test("configured speech uses saved speed, and stop releases audio", async () => {
  const originalFetch = globalThis.fetch;
  const originalAudio = globalThis.Audio;
  let paused = false;
  let rate = 0;
  globalThis.fetch = async () =>
    new Response(new Blob(["wav"]), {
      headers: { "X-Playback-Speed": "1.5" },
    });
  globalThis.Audio = class {
    src = "";
    set playbackRate(value: number) {
      rate = value;
    }
    play() {
      return Promise.resolve();
    }
    pause() {
      paused = true;
    }
  } as unknown as typeof Audio;
  try {
    const player = new ReadAloudPlayer();
    await player.play("Hello", () => {});
    assert.equal(rate, 1.5);
    player.stop();
    assert.equal(paused, true);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.Audio = originalAudio;
  }
});

test("runtime failure falls back, but cancelled requests never speak", async () => {
  const originalFetch = globalThis.fetch;
  const originals = [globalThis.window, globalThis.SpeechSynthesisUtterance];
  let spoken = 0;
  globalThis.window = {
    speechSynthesis: {
      cancel() {},
      speak() {
        spoken++;
      },
    },
  } as unknown as Window & typeof globalThis;
  globalThis.SpeechSynthesisUtterance =
    class {} as typeof SpeechSynthesisUtterance;
  try {
    globalThis.fetch = async () => new Response(null, { status: 503 });
    const player = new ReadAloudPlayer();
    await player.play("Hello", () => {});
    assert.equal(spoken, 1);
    let reject!: (error: Error) => void;
    globalThis.fetch = () =>
      new Promise((_, fail) => {
        reject = fail;
      });
    const pending = player.play("Cancelled", () => {});
    player.stop();
    reject(new Error("aborted"));
    await pending;
    assert.equal(spoken, 1);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.window = originals[0] as Window & typeof globalThis;
    globalThis.SpeechSynthesisUtterance =
      originals[1] as typeof SpeechSynthesisUtterance;
  }
});

test("long answers play part by part and keep the chosen speed", async () => {
  const originalFetch = globalThis.fetch;
  const originalAudio = globalThis.Audio;
  const originals = [globalThis.window, globalThis.SpeechSynthesisUtterance];
  const tick = () => new Promise((resolve) => setTimeout(resolve, 5));
  const requested: string[] = [];
  const players: any[] = [];
  const spoken: string[] = [];
  let finished = 0;
  globalThis.fetch = async (url, init) => {
    const { text } = JSON.parse(String(init?.body));
    if (String(url).endsWith("/parts"))
      return Response.json({ parts: ["One.", "Two.", "Three.", "Four."] });
    requested.push(text);
    if (text === "Three.") return new Response(null, { status: 502 });
    return new Response(new Blob(["wav"]));
  };
  globalThis.Audio = class {
    src = "";
    duration = 5;
    playbackRate = 1;
    constructor() {
      players.push(this);
    }
    play() {
      return Promise.resolve();
    }
    pause() {}
  } as unknown as typeof Audio;
  globalThis.window = {
    speechSynthesis: {
      cancel() {},
      speak(utterance: any) {
        spoken.push(utterance.text);
        utterance.onend?.();
      },
    },
  } as unknown as Window & typeof globalThis;
  globalThis.SpeechSynthesisUtterance = class {
    text: string;
    constructor(text: string) {
      this.text = text;
    }
  } as unknown as typeof SpeechSynthesisUtterance;
  try {
    const player = new ReadAloudPlayer();
    await player.play("# One", () => finished++);
    await tick();
    // Only the next part is prepared ahead.
    assert.deepEqual(requested, ["One.", "Two."]);
    player.setSpeed(2);
    players[0].onended();
    await tick();
    assert.equal(players[1].playbackRate, 2);
    assert.deepEqual(requested, ["One.", "Two.", "Three."]);
    assert.equal(finished, 0);
    players[1].onended();
    await tick();
    // A failed part continues in the browser voice from where it stopped.
    assert.deepEqual(spoken, ["Three.", "Four."]);
    assert.equal(finished, 1);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.Audio = originalAudio;
    globalThis.window = originals[0] as Window & typeof globalThis;
    globalThis.SpeechSynthesisUtterance =
      originals[1] as typeof SpeechSynthesisUtterance;
  }
});

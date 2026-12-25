import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import {
  VAD_NOISE_MULTIPLIER,
  noiseFloorAfter,
} from "../src/voice/responseControl.ts";

function player() {
  let Processor: any;
  const posted: any[] = [];
  vm.runInNewContext(
    readFileSync(
      new URL(
        "../public/worklets/voice-playback-processor.js",
        import.meta.url,
      ),
      "utf8",
    ),
    {
      sampleRate: 24000,
      Int16Array,
      AudioWorkletProcessor: class {
        port = { postMessage: (m: any) => posted.push(m), onmessage: null };
      },
      registerProcessor: (_: string, cls: any) => (Processor = cls),
    },
  );
  const node = new Processor();
  return {
    send: (data: object) => node.port.onmessage({ data }),
    play: (samples: number) => {
      const out = new Float32Array(samples);
      node.process([], [[out]]);
      return [...out].map((v) => Math.round(v * 32768));
    },
  };
}

test("a paused answer is silent and then carries on from the same sample", () => {
  const { send, play } = player();
  send({ type: "append", buffer: new Int16Array([1, 2, 3, 4, 5, 6]).buffer });
  assert.deepEqual(play(2), [1, 2]);
  send({ type: "pause" });
  assert.deepEqual(play(3), [0, 0, 0]);
  send({ type: "append", buffer: new Int16Array([7]).buffer });
  send({ type: "resume" });
  assert.deepEqual(play(6), [3, 4, 5, 6, 7, 0]);
});

test("clearing ends a pause, so that the next answer is heard", () => {
  const { send, play } = player();
  send({ type: "append", buffer: new Int16Array([1, 2]).buffer });
  send({ type: "pause" });
  send({ type: "clear" });
  send({ type: "append", buffer: new Int16Array([8, 9]).buffer });
  assert.deepEqual(play(2), [8, 9]);
});

test("the same noise does not pause the answer twice, a louder voice does", () => {
  const threshold = noiseFloorAfter(0.01, 0.05) * VAD_NOISE_MULTIPLIER;
  assert.ok(0.05 < threshold && threshold < 0.07);
  // A louder room is never forgotten.
  assert.equal(noiseFloorAfter(0.1, 0.05), 0.1);
});

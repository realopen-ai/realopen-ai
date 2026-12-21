import test from "node:test";
import assert from "node:assert/strict";
import { canGenerateSpeech } from "../src/lib/speechReadiness.ts";

test("healthy native speech metadata permits generation before the model is loaded", () => {
  assert.equal(
    canGenerateSpeech({
      ready: true,
      enabled: true,
      runtime: "host-native",
      tts: {
        provider: "pocket-tts",
        model: "pocket-tts",
        loaded: false,
        sample_rate: 24000,
      },
    }),
    true,
  );
});
test("explicit TTS validity works independently of speech recognition readiness", () => {
  assert.equal(
    canGenerateSpeech({
      ready: false,
      enabled: true,
      asr: { valid: false },
      tts: { valid: true },
    }),
    true,
  );
  assert.equal(
    canGenerateSpeech({ ready: true, enabled: true, tts: { valid: false } }),
    false,
  );
});
test("disabled, failed, and unknown runtime states remain blocked", () => {
  for (const status of [
    null,
    {},
    { ready: true, enabled: false, tts: { valid: true } },
    { ready: false, enabled: true, tts: { loaded: false } },
    { ready: true, enabled: true, tts: false },
    { ready: true, enabled: true },
  ])
    assert.equal(canGenerateSpeech(status), false);
});

import test from "node:test";
import assert from "node:assert/strict";
import {
  audioClient,
  parseAudioClip,
  removedSeconds,
} from "../src/api/audioClient.ts";
const id = "00000000-0000-0000-0000-000000000001";
const clip = {
  id,
  text: "Talk (enhanced)",
  voice: "",
  duration: 7,
  created_at: "2026-01-01T00:00:00Z",
  audio_url: `/api/studio/audio/${id}/audio`,
  original_url: `/api/studio/audio-enhance/${id}/original`,
  normalized: true,
  original_duration: 10,
};

test("enhanced clips report the time removed from pauses", () => {
  assert.equal(removedSeconds(parseAudioClip(clip)), 3);
  // Clips saved before pauses could be shortened have no original length.
  const { original_duration: _, ...older } = clip;
  assert.equal(removedSeconds(parseAudioClip(older)), 0);
  for (const original_duration of [0, -1, NaN, "10"])
    assert.throws(() => parseAudioClip({ ...clip, original_duration }));
});

test("the chosen pause length is sent with the recording", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (_url, init) => {
    const body = init?.body as FormData;
    assert.equal(body.get("clip_id"), id);
    assert.equal(body.get("pauses"), "tight");
    return Response.json(clip);
  };
  try {
    const signal = new AbortController().signal;
    assert.deepEqual(
      await audioClient.enhance(id, "off", false, "tight", signal),
      clip,
    );
  } finally {
    globalThis.fetch = original;
  }
});

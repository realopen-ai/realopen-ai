import test from "node:test";
import assert from "node:assert/strict";
import {
  attachedCaptions,
  captionRangeError,
  defaultCaptionStyle,
  parseCaptionCues,
} from "../src/lib/videoCaptions.ts";
import { videoClient } from "../src/api/videoClient.ts";
const cues = [{ id: "one", start: 1, end: 2, text: "Hello <world>" }];

test("caption imports and stored tracks reject malformed, overlapping, or out-of-range cues", () => {
  assert.deepEqual(parseCaptionCues(cues, 3), cues);
  for (const value of [
    [],
    [{ ...cues[0], start: NaN }],
    [{ ...cues[0], text: 5 }],
    [...cues, { ...cues[0], id: "two" }],
    [{ ...cues[0], end: 4 }],
  ])
    assert.throws(() => parseCaptionCues(value, 3));
  assert.equal(attachedCaptions({ captions: { mode: "burn", cues } }, 3), null);
  assert.deepEqual(attachedCaptions({ captions: { mode: "soft", cues } }, 3), {
    mode: "soft",
    cues,
    style: defaultCaptionStyle,
  });
  assert.equal(
    attachedCaptions({ captions: { mode: "soft", cues: [] } }, 3),
    null,
  );
});

test("video export requires captions to overlap the selected source range", () => {
  const value = { mode: "soft" as const, cues, style: defaultCaptionStyle };
  assert.equal(captionRangeError(value, 3, 0, null), false);
  assert.equal(captionRangeError(value, 3, 2, 3), true);
  assert.equal(captionRangeError(value, 3, 1.5, 2.5), false);
  assert.equal(captionRangeError({ ...value, cues: [] }, 3, 0, null), true);
  assert.equal(captionRangeError(null, 3, 0, null), false);
});

test("caption files upload as multipart and exports carry an inline cue snapshot", async () => {
  const original = globalThis.fetch;
  const id = "12345678-1234-1234-1234-123456789abc";
  const calls: { url: string; init?: RequestInit }[] = [];
  globalThis.fetch = async (input, init) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.endsWith("/subtitles/import"))
      return new Response(JSON.stringify({ cues }));
    return new Response(
      JSON.stringify({
        id,
        operation: "edit",
        state: "waiting",
        created_at: "2026-12-16T00:00:00Z",
        message: "Waiting",
        parameters: JSON.parse(String(init?.body)),
        result: null,
      }),
    );
  };
  try {
    assert.deepEqual(
      await videoClient.importCaptions(new File(["SRT"], "subs.srt")),
      cues,
    );
    assert.ok(calls[0].init?.body instanceof FormData);
    await videoClient.edit(id, {
      start: 0,
      end: null,
      crop: null,
      speed: 1,
      audio: "keep",
      audio_clip_id: null,
      audio_upload_id: null,
      quality: "high",
      scale: "original",
      captions: { mode: "burn", cues, style: defaultCaptionStyle },
    });
    const body = JSON.parse(String(calls[1].init?.body));
    assert.deepEqual(body.options.captions.cues, cues);
    assert.equal(body.options.captions.mode, "burn");
  } finally {
    globalThis.fetch = original;
  }
});

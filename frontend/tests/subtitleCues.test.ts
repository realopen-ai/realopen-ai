import test from "node:test";
import assert from "node:assert/strict";
import { activeSubtitle, subtitleError } from "../src/lib/subtitleCues.ts";
import { mediaPreviewUrl } from "../src/lib/mediaPreviewUrl.ts";
const first = { id: "one", start: 0, end: 1, text: "مرحبا" };
const second = { id: "two", start: 2, end: 3, text: "Hello" };

test("subtitle preview follows edited intervals and is empty in gaps", () => {
  assert.equal(activeSubtitle([first, second], 0.5)?.id, "one");
  assert.equal(activeSubtitle([first, second], 1), undefined);
  assert.equal(activeSubtitle([first, second], 1.5), undefined);
  assert.equal(activeSubtitle([first, second], 2)?.id, "two");
  assert.equal(activeSubtitle([first, second], 3), undefined);
});

test("subtitle drafts reject invalid times, overlaps, blank text and duplicate IDs", () => {
  assert.equal(subtitleError([first, second], 3), null);
  assert.equal(subtitleError([{ ...first, start: NaN }], 3), "time");
  assert.equal(subtitleError([{ ...first, end: 0.0001 }], 3), "time");
  assert.equal(subtitleError([{ ...first, end: 4 }], 3), "time");
  assert.equal(subtitleError([first, { ...second, start: 0.5 }], 3), "overlap");
  assert.equal(subtitleError([{ ...first, text: "  " }], 3), "text");
  assert.equal(subtitleError([first, { ...second, id: "one" }], 3), "time");
  assert.equal(
    subtitleError(
      Array.from({ length: 3001 }, () => first),
      3,
    ),
    "limit",
  );
  assert.equal(
    subtitleError([{ ...first, text: "a".repeat(1000001) }], 3),
    "limit",
  );
  assert.equal(subtitleError([{ ...first, end: 3.367 }], 3.366667), null);
});

test("transcript preview URLs remain restricted to canonical local routes", () => {
  const id = "12345678-1234-1234-1234-123456789abc";
  const url = `/api/studio/transcripts/${id}/preview`;
  assert.equal(mediaPreviewUrl(url, "http://localhost"), url);
  for (const bad of [
    "javascript:alert(1)",
    `${url}?src=evil`,
    `${url}/../secret`,
    `https://evil.test${url}`,
    "/api/studio/transcripts/../preview",
  ])
    assert.equal(mediaPreviewUrl(bad, "http://localhost"), undefined);
});

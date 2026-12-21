import test from "node:test";
import assert from "node:assert/strict";
import { trimError, previewTrimRange } from "../src/lib/trimRange.ts";
import type {
  ConverterSource,
  ConvertOptions,
} from "../src/api/converterClient.ts";
const source: ConverterSource = {
  id: "00000000-0000-0000-0000-000000000001",
  name: "clip.mp4",
  kind: "video",
  size: 123,
  width: 64,
  height: 48,
  duration: 60,
  audio: true,
};
const options: ConvertOptions = {
  format: "mp4",
  quality: "balanced",
  max_edge: 0,
  bitrate: 192,
  fps: 12,
  gif_seconds: 10,
  trim_start: 5,
  trim_end: 20,
};

test("trim preview uses absolute times and clamps a shared end to each file", () => {
  assert.deepEqual(previewTrimRange(source, options, true), {
    start: 5,
    end: 20,
  });
  assert.deepEqual(
    previewTrimRange({ ...source, duration: 10 }, options, true),
    { start: 5, end: 10 },
  );
  assert.deepEqual(
    previewTrimRange(source, { ...options, trim_end: null }, true),
    { start: 5, end: 60 },
  );
  assert.equal(previewTrimRange(source, options, false), null);
  assert.equal(
    previewTrimRange({ ...source, kind: "image" }, options, true),
    null,
  );
});

test("trim validation rejects invalid or out-of-file ranges and enforces explicit GIF lengths", () => {
  for (const range of [
    { trim_start: -1 },
    { trim_start: Infinity },
    { trim_end: NaN },
    { trim_end: 5 },
    { trim_end: 1801 },
  ])
    assert.equal(trimError(source, { ...options, ...range }, true), "invalid");
  assert.equal(trimError({ ...source, duration: 3 }, options, true), "outside");
  assert.equal(
    trimError(source, { ...options, format: "gif", trim_end: 36 }, true),
    "gif",
  );
  assert.equal(
    trimError(source, { ...options, format: "gif", trim_end: null }, true),
    "gif",
  );
  assert.equal(
    trimError(source, { ...options, format: "gif", trim_end: 35 }, true),
    null,
  );
  assert.equal(
    trimError(
      { ...source, duration: 10 },
      { ...options, format: "gif", trim_end: 100 },
      true,
    ),
    null,
  );
});

test("timeline handles cannot cross each other or leave the source duration", async () => {
  const { moveTrimBoundary, trimBoundaryFrame } =
    await import("../src/lib/trimRange.ts");
  assert.deepEqual(moveTrimBoundary("start", -10, 2, 8, 10), {
    start: 0,
    end: 8,
  });
  assert.deepEqual(moveTrimBoundary("start", 9, 2, 8, 10), {
    start: 7.99,
    end: 8,
  });
  assert.deepEqual(moveTrimBoundary("end", 20, 2, 8, 10), {
    start: 2,
    end: 10,
  });
  assert.deepEqual(moveTrimBoundary("end", 1, 2, 8, 10), {
    start: 2,
    end: 2.01,
  });
  assert.equal(moveTrimBoundary("end", NaN, 2, 8, 10), null);
  assert.deepEqual(moveTrimBoundary("end", 2.399999991, 0, 4, 4), {
    start: 0,
    end: 2.4,
  });
  assert.equal(trimBoundaryFrame("start", 2, 8, 10), 2);
  assert.equal(trimBoundaryFrame("end", 2, 8, 10), 7.999);
  assert.equal(trimBoundaryFrame("end", 2, 10, 10), 9.999);
});

test("a too-long GIF selection can still be previewed while export validation blocks it", () => {
  const gif = { ...options, format: "gif" as const, trim_end: 50 };
  assert.equal(trimError(source, gif, true), "gif");
  assert.deepEqual(previewTrimRange(source, gif, true), { start: 5, end: 50 });
});

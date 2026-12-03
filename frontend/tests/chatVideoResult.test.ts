import test from "node:test";
import assert from "node:assert/strict";
import { chatVideoResult } from "../src/lib/chatVideoResult.ts";
const id = "12345678-1234-1234-1234-123456789abc";
test("chat video actions reconstruct trusted media and Studio URLs", () => {
  assert.deepEqual(chatVideoResult({ type: "video", id }), {
    media: `/api/studio/video/assets/${id}/media`,
    download: `/api/studio/video/assets/${id}/media?download=true`,
    studio: `/studio?mode=video&video=${id}`,
  });
});
test("chat videos reject foreign URLs, paths, markup and other output types", () => {
  for (const id of [
    undefined,
    "",
    "../secret",
    "https://evil.test/video",
    "<video>",
    "javascript:alert(1)",
    "12345678-1234-1234-1234-123456789abc?x=1",
  ])
    assert.equal(chatVideoResult({ type: "video", id }), undefined);
  assert.equal(chatVideoResult({ type: "image", id }), undefined);
});

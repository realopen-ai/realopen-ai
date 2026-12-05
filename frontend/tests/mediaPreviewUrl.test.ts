import test from "node:test";
import assert from "node:assert/strict";
import { mediaPreviewUrl } from "../src/lib/mediaPreviewUrl.ts";
const origin = "http://localhost:5173";
const id = "12345678-1234-1234-1234-123456789abc";

test("media previews accept only canonical converter endpoints and same-origin media blobs", () => {
  const converted = `/api/studio/converter/${id}/download?preview=true`;
  const blob = `blob:${origin}/${id}`;
  assert.equal(mediaPreviewUrl(converted, origin), converted);
  assert.equal(mediaPreviewUrl(blob, origin), blob);
  assert.equal(
    mediaPreviewUrl(`blob:https://app.example/${id}`, "https://app.example"),
    `blob:https://app.example/${id}`,
  );
});

test("media previews reject markup, executable schemes, remote URLs, and injected path or query data", () => {
  const invalid = [
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    'data:image/svg+xml,<svg onload="alert(1)">',
    "<img src=x onerror=alert(1)>",
    `blob:${origin}/${id}\" onerror=\"alert(1)`,
    `blob:https://evil.example/${id}`,
    `blob:${origin}@evil.example/${id}`,
    `blob:${origin}/${id}/extra`,
    `blob:${origin}/${id}?html=<script>`,
    `blob:${origin}/%3Cscript%3E`,
    `https://evil.example/${id}`,
    `//evil.example/api/studio/converter/${id}/download?preview=true`,
    `/api/studio/converter/${id}/download?preview=true&extra=1`,
    `/api/studio/converter/${id}/download?preview=true#<svg>`,
    `/api/studio/converter/../../etc/passwd/download?preview=true`,
    `/api/studio/converter/${"-".repeat(36)}/download?preview=true`,
    ` /api/studio/converter/${id}/download?preview=true`,
  ];
  for (const value of invalid)
    assert.equal(mediaPreviewUrl(value, origin), undefined, value);
});

test("blob previews reject opaque or malformed origins", () => {
  assert.equal(mediaPreviewUrl(`blob:null/${id}`, "null"), undefined);
  assert.equal(mediaPreviewUrl(`blob:file:///${id}`, "file://"), undefined);
  assert.equal(
    mediaPreviewUrl(`blob:${origin}/${id}`, origin + "/extra"),
    undefined,
  );
});

test("saved speech URLs are canonical and reject injected, external, and modified paths", () => {
  const audio = `/api/studio/audio/${id}/audio`;
  assert.equal(mediaPreviewUrl(audio, origin), audio);
  for (const value of [
    `${audio}?download=true`,
    `${audio}#fragment`,
    `${audio}/../secret`,
    `${audio}\" onerror=\"alert(1)`,
    `https://example.com${audio}`,
    `/api/studio/audio/not-a-uuid/audio`,
    `/api/studio/audio/${id}/audio.wav`,
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
  ])
    assert.equal(mediaPreviewUrl(value, origin), undefined, value);
});

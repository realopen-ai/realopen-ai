import test from "node:test";
import assert from "node:assert/strict";
import { voiceClient } from "../src/api/voiceClient.ts";

test("voice previews use a fixed preview request without changing saved preferences or creating clips", async () => {
  const original = globalThis.fetch;
  const controller = new AbortController();
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/voice/preview");
    assert.equal(init?.signal, controller.signal);
    assert.deepEqual(JSON.parse(String(init?.body)), { voice: "anna" });
    return new Response(new Blob(["RIFF audio"]), {
      headers: { "content-type": "audio/wav" },
    });
  };
  try {
    assert.ok((await voiceClient.preview("anna", controller.signal)).size > 0);
  } finally {
    globalThis.fetch = original;
  }
});
test("custom names and deletion are forwarded to voice settings endpoints using stable IDs", async () => {
  const original = globalThis.fetch;
  const calls: unknown[] = [];
  globalThis.fetch = async (url, init) => {
    calls.push([url, init?.method, init?.body]);
    return new Response("{}");
  };
  try {
    await voiceClient.rename("voice-123", "My narrator");
    await voiceClient.delete("voice-123");
    assert.deepEqual(calls, [
      [
        "/api/voice/voices/voice-123",
        "PATCH",
        JSON.stringify({ name: "My narrator" }),
      ],
      ["/api/voice/voices/voice-123", "DELETE", undefined],
    ]);
  } finally {
    globalThis.fetch = original;
  }
});
test("unavailable preview and malformed readiness fail explicitly", async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response('{"detail":"Check your connection and retry."}', {
        status: 502,
      });
    await assert.rejects(
      voiceClient.prepare("anna", new AbortController().signal),
      /Check your connection/,
    );
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({ voices: [{}], management_available: true }),
      );
    await assert.rejects(voiceClient.catalog(), /Invalid voice/);
  } finally {
    globalThis.fetch = original;
  }
});

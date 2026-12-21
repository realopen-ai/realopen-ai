import test from "node:test";
import assert from "node:assert/strict";
import { parseVideo, parseVideoJob } from "../src/api/videoClient.ts";
import { mediaPreviewUrl } from "../src/lib/mediaPreviewUrl.ts";
const id = "12345678-1234-1234-1234-123456789abc";
const asset = {
  id,
  name: "Video",
  origin: "generated",
  created_at: "2026-12-02T00:00:00Z",
  width: 1152,
  height: 720,
  duration: 25 / 24,
  size: 1024,
  audio: false,
  media_type: "video/mp4",
  recipe: { seed: 42 },
  media_url: `/api/studio/video/assets/${id}/media`,
  thumbnail_url: `/api/studio/video/assets/${id}/thumbnail`,
};
test("video assets require canonical local preview endpoints and finite media metadata", () => {
  assert.equal(parseVideo(asset).height, 720);
  for (const patch of [
    { id: "../escape" },
    { media_url: "https://example.com/a.mp4" },
    { thumbnail_url: "data:text/html,test" },
    { width: NaN },
    { duration: 0 },
    { audio: "yes" },
    { created_at: "garbage" },
  ])
    assert.throws(() => parseVideo({ ...asset, ...patch }));
  assert.equal(
    mediaPreviewUrl(asset.media_url, "http://localhost:5173"),
    asset.media_url,
  );
  for (const suffix of [
    "?download=true",
    "#test",
    "/../source",
    '" onerror="bad',
  ])
    assert.equal(
      mediaPreviewUrl(asset.media_url + suffix, "http://localhost:5173"),
      undefined,
    );
});
test("durable job parsing validates terminal results and states", () => {
  const job = {
    id,
    operation: "generate",
    created_at: asset.created_at,
    state: "completed",
    message: "Ready",
    parameters: { seconds: 1 },
    result: asset,
  };
  assert.equal(parseVideoJob(job).result?.width, 1152);
  assert.throws(() => parseVideoJob({ ...job, state: "unknown" }));
  assert.throws(() =>
    parseVideoJob({
      ...job,
      result: { ...asset, media_url: "javascript:bad" },
    }),
  );
});

test("model catalogue rejects malformed readiness and generation forwards the selected model", async () => {
  const { videoClient } = await import("../src/api/videoClient.ts");
  const original = globalThis.fetch;
  const model = "ltx:Lightricks/LTX-Video-13B-0.9.8-distilled";
  const choice = {
    id: model,
    label: "LTX-Video 13B",
    default: true,
    eligible: true,
    installed: true,
    reason: "",
    steps: 8,
    precision: "Q8",
    evidence: "public",
  };
  const config = {
    model,
    models: [choice],
    eligible: true,
    installed: true,
    enabled: true,
    editing_ready: true,
  };
  try {
    globalThis.fetch = async () => new Response(JSON.stringify(config));
    assert.equal((await videoClient.config()).models[0].id, model);
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({ ...config, models: [{ ...choice, steps: NaN }] }),
      );
    await assert.rejects(() => videoClient.config(), /catalogue/);
    let sent: Record<string, unknown> = {};
    globalThis.fetch = async (_input, init) => {
      sent = JSON.parse(String(init?.body));
      return new Response(
        JSON.stringify({
          id,
          operation: "generate",
          created_at: asset.created_at,
          state: "waiting",
          message: "Waiting",
          parameters: { model },
          result: null,
        }),
      );
    };
    await videoClient.generate({
      model,
      prompt: "gentle motion",
      image_id: id,
      seconds: 2,
      seed: 42,
    });
    assert.equal(sent.model, model);
  } finally {
    globalThis.fetch = original;
  }
});

test("continuation sends the source id and parses durable extension jobs", async () => {
  const { videoClient } = await import("../src/api/videoClient.ts");
  const original = globalThis.fetch;
  let sent: Record<string, unknown> = {},
    route = "";
  globalThis.fetch = async (input, init) => {
    route = String(input);
    sent = JSON.parse(String(init?.body));
    return new Response(
      JSON.stringify({
        id,
        operation: "continue",
        created_at: asset.created_at,
        state: "waiting",
        message: "Waiting",
        parameters: sent,
        result: null,
      }),
    );
  };
  try {
    const job = await videoClient.extend({
      source_id: id,
      prompt: "Continue the motion",
      seconds: 2,
      seed: 43,
    });
    assert.equal(route, "/api/studio/video/continue");
    assert.equal(sent.source_id, id);
    assert.equal(sent.seconds, 2);
    assert.equal(job.operation, "continue");
    await assert.rejects(() =>
      videoClient.extend({
        source_id: "../private",
        prompt: "Motion",
        seconds: 1,
        seed: null,
      }),
    );
  } finally {
    globalThis.fetch = original;
  }
});

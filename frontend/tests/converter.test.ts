import test from "node:test";
import assert from "node:assert/strict";
import {
  converterClient,
  compatible,
  parseSource,
  parseResult,
  type ConverterSource,
} from "../src/api/converterClient.ts";
const id = "00000000-0000-0000-0000-000000000001";
const source: ConverterSource = {
  id,
  name: "photo.png",
  size: 100,
  kind: "image",
  width: 32,
  height: 24,
  duration: 0,
  audio: false,
};
const result = {
  format: "png",
  filename: "photo.png",
  size: 99,
  download_url: `/api/studio/converter/${id}/download`,
};
const options = {
  format: "png" as const,
  quality: "balanced" as const,
  max_edge: 0,
  bitrate: 192,
  fps: 12,
  gif_seconds: 10,
};

test("converter offers compatible formats and audio extraction only for actual audio streams", () => {
  assert.equal(compatible(source, "image"), true);
  assert.equal(compatible(source, "audio"), false);
  assert.equal(compatible(source, "video"), false);
  const video = { ...source, kind: "video" as const, audio: true };
  for (const kind of ["image", "audio", "video", "animation"] as const)
    assert.equal(compatible(video, kind), true);
  assert.equal(
    compatible({ ...source, kind: "audio", audio: true }, "image"),
    false,
  );
  assert.equal(compatible({ ...source, kind: "animation" }, "audio"), false);
});

test("converter rejects invalid source metadata and external download URLs", () => {
  assert.deepEqual(parseSource(source), source);
  assert.deepEqual(parseResult(result, id), result);
  for (const value of [
    {},
    { ...source, id: "../../etc" },
    { ...source, size: NaN },
    { ...source, kind: "document" },
    { ...source, audio: "yes" },
  ])
    assert.throws(() => parseSource(value));
  for (const value of [
    {},
    { ...result, format: "exe" },
    { ...result, download_url: "https://example.com/evil" },
    { ...result, size: Infinity },
  ])
    assert.throws(() => parseResult(value, id));
});

test("converter reads split progress messages and waits for a valid completed file", async () => {
  const original = globalThis.fetch;
  const encoder = new TextEncoder();
  const events: unknown[] = [];
  globalThis.fetch = async (url, init) => {
    assert.equal(url, `/api/studio/converter/${id}/convert`);
    assert.deepEqual(JSON.parse(String(init?.body)), options);
    assert.ok(init?.signal);
    return new Response(
      new ReadableStream({
        start(controller) {
          for (const value of [
            '{"event":"sta',
            'tus","stage":"waiting"}\n{"event":"progress","percent":42}\n',
            JSON.stringify({ event: "complete", result }),
          ])
            controller.enqueue(encoder.encode(value));
          controller.close();
        },
      }),
    );
  };
  try {
    assert.deepEqual(
      await converterClient.convert(
        id,
        options,
        (event) => events.push(event),
        new AbortController().signal,
      ),
      result,
    );
    assert.deepEqual(events, [
      { event: "status" },
      { event: "progress", percent: 42 },
    ]);
  } finally {
    globalThis.fetch = original;
  }
});

test("converter cannot report success on truncated, failed, or malformed progress streams", async () => {
  const original = globalThis.fetch;
  try {
    for (const stream of [
      '{"event":"progress","percent":20}\n',
      '{"event":"progress","percent":-1}\n',
      '{"event":"error","message":"Conversion failed"}\n',
      "invalid-json",
    ]) {
      globalThis.fetch = async () => new Response(stream);
      await assert.rejects(
        converterClient.convert(
          id,
          options,
          () => {},
          new AbortController().signal,
        ),
      );
    }
  } finally {
    globalThis.fetch = original;
  }
});

test("converter preserves cancellation rather than accepting a completed result", async () => {
  const original = globalThis.fetch;
  const controller = new AbortController();
  globalThis.fetch = async () => {
    controller.abort();
    return new Response(JSON.stringify({ event: "complete", result }));
  };
  try {
    await assert.rejects(
      converterClient.convert(id, options, () => {}, controller.signal),
      { name: "AbortError" },
    );
  } finally {
    globalThis.fetch = original;
  }
});

test("converter previews browser-friendly images, animation, audio and video, leaving TIFF downloadable", async () => {
  const { conversionPreviewKind } =
    await import("../src/api/converterClient.ts");
  for (const format of ["png", "jpeg", "webp", "gif"] as const)
    assert.equal(conversionPreviewKind(format), "image");
  for (const format of ["wav", "mp3", "flac", "ogg"] as const)
    assert.equal(conversionPreviewKind(format), "audio");
  for (const format of ["mp4", "webm"] as const)
    assert.equal(conversionPreviewKind(format), "video");
  assert.equal(conversionPreviewKind("pdf"), "pdf");
  assert.equal(conversionPreviewKind("tiff"), null);
});

test("converter sends a target size only to formats that support one", async () => {
  const { requestOptions, targetSizeValid } =
    await import("../src/api/converterClient.ts");
  const target = { ...options, target_mb: 5 };
  assert.equal(requestOptions({ ...target, format: "mp4" }).target_mb, 5);
  assert.equal(requestOptions({ ...target, format: "png" }).target_mb, null);
  assert.deepEqual(requestOptions(options), options);
  for (const [target_mb, valid] of [
    [null, true],
    [0.05, true],
    [200, true],
    [0, false],
    [201, false],
    [NaN, false],
  ] as const)
    assert.equal(
      targetSizeValid({ ...options, format: "webp", target_mb }),
      valid,
    );
  assert.equal(
    targetSizeValid({ ...options, format: "png", target_mb: NaN }),
    true,
  );
});

test("converter reports the space saved, never an increase", async () => {
  const { savedPercent } = await import("../src/api/converterClient.ts");
  const saved = (size: number, source_size?: number) =>
    savedPercent({ ...parseResult(result, id), size, source_size });
  assert.equal(saved(25, 100), 75);
  assert.equal(saved(100, 100), null);
  assert.equal(saved(150, 100), null);
  assert.equal(saved(99.9, 100), null);
  assert.equal(saved(25), null);
  assert.throws(() => parseResult({ ...result, source_size: NaN }, id));
});

test("converter turns PDF pages into images and only images into PDFs", async () => {
  const { requestOptions, resultLabel, resultPreviewKind } =
    await import("../src/api/converterClient.ts");
  const pdf = { ...source, kind: "document" as const, pages: 3 };
  assert.deepEqual(parseSource(pdf), pdf);
  assert.throws(() => parseSource({ ...pdf, pages: undefined }));
  assert.throws(() => parseSource({ ...pdf, pages: 0 }));
  assert.equal(compatible(pdf, "image"), true);
  for (const kind of ["audio", "video", "animation"] as const)
    assert.equal(compatible(pdf, kind), false);
  assert.equal(compatible(pdf, "document"), true);
  assert.equal(compatible(source, "document"), true);
  assert.equal(compatible({ ...source, kind: "video" }, "document"), false);
  const target = { ...options, format: "jpeg" as const, target_mb: 1 };
  assert.equal(requestOptions(target, source).target_mb, 1);
  assert.equal(requestOptions(target, pdf).target_mb, null);
  const compress = { ...target, format: "pdf" as const };
  assert.equal(requestOptions(compress, pdf).target_mb, 1);
  assert.equal(requestOptions(compress, source).target_mb, null);
  const zip = { ...parseResult(result, id), filename: "photo.zip" };
  assert.equal(resultPreviewKind(zip), null);
  assert.equal(resultLabel(zip), "PNG · ZIP");
  assert.equal(resultPreviewKind(parseResult(result, id)), "image");
});

test("converter combines images in order and accepts only a PDF back", async () => {
  const original = globalThis.fetch;
  const ids = [id, id.replace(/1$/, "2")];
  let type = "application/pdf";
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/studio/converter/combine");
    assert.deepEqual(JSON.parse(String(init?.body)), { ids });
    return new Response("%PDF-", { headers: { "Content-Type": type } });
  };
  try {
    const signal = new AbortController().signal;
    assert.equal((await converterClient.combine(ids, signal)).size, 5);
    type = "text/html";
    await assert.rejects(converterClient.combine(ids, signal));
  } finally {
    globalThis.fetch = original;
  }
});

test("converter frames a source only when it is really a PDF", async () => {
  const { sourcePreviewKind } = await import("../src/api/converterClient.ts");
  const pdf = { ...source, kind: "document" as const, pages: 1 };
  assert.equal(sourcePreviewKind(pdf, { type: "application/pdf" }), "pdf");
  for (const type of ["text/html", "image/svg+xml", ""])
    assert.equal(sourcePreviewKind(pdf, { type }), null);
  const animation = { ...source, kind: "animation" as const };
  assert.equal(sourcePreviewKind(animation, { type: "image/gif" }), "image");
  assert.equal(sourcePreviewKind(source, { type: "image/png" }), "image");
});

test("converter offers frame intervals only for images made from moving pictures", async () => {
  const { canTakeFrames, requestOptions } =
    await import("../src/api/converterClient.ts");
  const video = { ...source, kind: "video" as const };
  assert.equal(canTakeFrames("jpeg", video), true);
  assert.equal(canTakeFrames("png", { ...source, kind: "animation" }), true);
  assert.equal(canTakeFrames("mp4", video), false);
  assert.equal(canTakeFrames("png", source), false);
  const target = { ...options, format: "jpeg" as const, target_mb: 1 };
  // A size limit applies to one image, not to a ZIP of frames.
  const frames = { ...target, frame_every: 5 };
  assert.equal(requestOptions(frames, video).target_mb, null);
  assert.equal(requestOptions(frames, source).target_mb, 1);
  assert.equal(requestOptions(target, video).target_mb, 1);
});

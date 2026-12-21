import test from "node:test";
import assert from "node:assert/strict";
import {
  parseGenerationModels,
  fetchGenerationModels,
} from "../src/api/generationModelsClient.ts";
const fixture = () => ({
  groups: [
    {
      kind: "image",
      module: "image_generation",
      enabled: true,
      error: null,
      models: [
        {
          id: "mflux:test/model",
          title: "Image model",
          backend: "mlx",
          installed: true,
          available: true,
          eligible: true,
          default: true,
          can_install: false,
          precision: "Q8",
          steps: 8,
          reason: "",
        },
      ],
    },
    {
      kind: "video",
      module: "video_generation",
      enabled: false,
      error: null,
      models: [],
    },
  ],
});
test("managed inventory preserves installed, readiness, module, and profile metadata", () => {
  const groups = parseGenerationModels(fixture());
  assert.equal(groups[0].models[0].installed, true);
  assert.equal(groups[0].models[0].can_install, false);
  assert.equal(groups[1].enabled, false);
});
test("managed inventory rejects malformed status contracts", () => {
  const invalid: unknown[] = [null, {}, { groups: [] }];
  for (const mutate of [
    (f: any) => {
      f.groups[0].module = "video_generation";
    },
    (f: any) => {
      f.groups[0].models[0].installed = "true";
    },
    (f: any) => {
      f.groups[0].models[0].steps = -1;
    },
    (f: any) => {
      f.groups[0].models[0].evidence = "guessed";
    },
    (f: any) => {
      f.groups[1] = f.groups[0];
    },
  ]) {
    const data = fixture();
    mutate(data);
    invalid.push(data);
  }
  for (const value of invalid)
    assert.throws(() => parseGenerationModels(value));
});
test("generation listing loads independently of the generic runtime inventory", async () => {
  const original = globalThis.fetch;
  let path = "";
  globalThis.fetch = (async (input) => {
    path = String(input);
    return new Response(JSON.stringify(fixture()), { status: 200 });
  }) as typeof fetch;
  try {
    assert.equal((await fetchGenerationModels()).length, 2);
    assert.equal(path, "/api/model-manager/generation");
  } finally {
    globalThis.fetch = original;
  }
});

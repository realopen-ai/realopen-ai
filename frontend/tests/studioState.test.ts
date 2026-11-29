import test from "node:test";
import assert from "node:assert/strict";
import {
  canStartImage,
  dimensionPreset,
  normalizeDraft,
} from "../src/lib/studioState.ts";
const model = {
  id: "local",
  title: "Local",
  installed: true,
  img2img: true,
  inpainting: true,
  min_dimension: 256,
  max_dimension: 1024,
  dimension_step: 16,
  max_pixels: 768 * 1024,
  min_steps: 1,
  max_steps: 20,
  upscalers: ["none", "span"] as ("none" | "span")[],
  defaults: { width: 768, height: 1024, steps: 8, upscaler: "span" as const },
};
const config = { models: [model], module_enabled: true };
const input = {
  prompt: "a blue vase",
  model: "local",
  seed: 42,
  options: { ...model.defaults },
};
test("all generation entry points share candidate-specific guards", () => {
  assert.equal(canStartImage(input, config, false), true);
  for (const cfg of [
    { ...config, module_enabled: false },
    { ...config, models: [{ ...model, installed: false }] },
  ])
    assert.equal(canStartImage(input, cfg, false), false);
  assert.equal(canStartImage(input, config, true), false);
  assert.equal(
    canStartImage({ ...input, prompt: "x".repeat(4001) }, config, false),
    false,
  );
  assert.equal(
    canStartImage({ ...input, mask_image: "mask" }, config, false),
    false,
  );
  assert.equal(
    canStartImage(
      { ...input, source_image: "source", mask_image: "mask", strength: 0.1 },
      config,
      false,
    ),
    false,
  );
  assert.equal(
    canStartImage(
      { ...input, source_image: "source", mask_image: "mask", strength: 1 },
      config,
      false,
    ),
    true,
  );
});
test("untrusted persisted drafts are normalized by field and model limits", () => {
  const value = normalizeDraft(
    {
      prompt: "x".repeat(5000),
      width: "1024",
      height: Infinity,
      random: "false",
      inpaint: true,
      imageMode: true,
      strength: null,
      seed: "",
      upscaler: "unknown",
      sourceVariant: "evil",
    },
    config,
  );
  assert.equal(value.prompt.length, 4000);
  assert.equal(value.width, 768);
  assert.equal(value.height, 768);
  assert.equal(value.random, true);
  assert.equal(value.seed, "42");
  assert.equal(value.strength, 0.6);
  assert.equal(value.sourceVariant, "original");
  assert.equal(
    normalizeDraft(value, {
      ...config,
      models: [{ ...model, inpainting: false }],
    }).inpaint,
    false,
  );
});
test("presets respect both default dimensions and hardware pixel and step limits", () => {
  for (const kind of ["square", "portrait", "landscape"] as const) {
    const size = dimensionPreset(model, kind);
    assert.ok(size.width * size.height <= model.max_pixels);
    assert.equal(size.width % model.dimension_step, 0);
    assert.equal(size.height % model.dimension_step, 0);
  }
  assert.deepEqual(dimensionPreset(model, "portrait"), {
    width: 768,
    height: 1024,
  });
});

test("missing source selections and cleared numeric inputs cannot start", () => {
  assert.equal(canStartImage({ ...input, seed: NaN }, config, false), false);
  assert.equal(
    canStartImage(
      { ...input, source_generation_id: "", strength: 0.6 },
      config,
      false,
    ),
    false,
  );
  assert.equal(
    canStartImage(
      { ...input, source_image: "source", mask_generation_id: "", strength: 1 },
      config,
      false,
    ),
    false,
  );
  assert.equal(
    canStartImage(
      { ...input, options: { ...input.options, width: NaN } },
      config,
      false,
    ),
    false,
  );
});

test("installed image weights with an unavailable runtime cannot start or rerun", () => {
  const unavailable = {
    ...config,
    models: [{ ...model, backend: "ollama" as const, available: false }],
  };
  assert.equal(canStartImage(input, unavailable, false), false);
  assert.equal(
    canStartImage(
      input,
      { ...config, models: [{ ...model, available: true }] },
      false,
    ),
    true,
  );
});

test("an unavailable saved backend never silently switches the selected model", () => {
  const restored = normalizeDraft(
    {
      prompt: "a mug",
      model: "x/flux2-klein:4b",
      width: 512,
      height: 512,
      steps: 4,
      upscaler: "none",
    },
    config,
  );
  assert.equal(restored.model, "x/flux2-klein:4b");
  assert.equal(
    canStartImage({ ...input, model: restored.model }, config, false),
    false,
  );
  assert.equal(normalizeDraft({}, config).model, model.id);
});

test("numbered references require a capable model, valid count and no mask", () => {
  const cfg = {
    ...config,
    models: [
      {
        ...model,
        img2img: false,
        inpainting: false,
        multi_reference: true,
        max_references: 3,
      },
    ],
  };
  const refs = [{ image: "one" }, { image: "two" }, { generation_id: "saved" }];
  assert.equal(canStartImage({ ...input, references: refs }, cfg, false), true);
  assert.equal(
    canStartImage({ ...input, references: refs }, config, false),
    false,
  );
  for (const references of [
    [],
    [...refs, { image: "four" }],
    [{ image: "one", generation_id: "two" }],
    [{ generation_id: "saved", reference_index: 4 }],
  ])
    assert.equal(canStartImage({ ...input, references }, cfg, false), false);
  assert.equal(
    canStartImage(
      { ...input, references: refs, mask_image: "mask" },
      cfg,
      false,
    ),
    false,
  );
  assert.equal(
    canStartImage(
      { ...input, references: refs, source_image: "source", strength: 1 },
      cfg,
      false,
    ),
    false,
  );
});

test("saved reference draft retains order and never restores embedded upload data", () => {
  const id = "11111111-1111-4111-8111-111111111111";
  const draft = normalizeDraft({
    referenceMode: true,
    references: [
      { generation_id: id, reference_index: 3 },
      { image: "huge" },
      { generation_id: id, reference_index: 1 },
    ],
  });
  assert.deepEqual(draft.references, []);
  const restored = normalizeDraft({
    references: [
      { generation_id: id, reference_index: 3 },
      { generation_id: id, reference_index: 1 },
    ],
  });
  assert.deepEqual(restored.references, [
    { generation_id: id, reference_index: 3 },
    { generation_id: id, reference_index: 1 },
  ]);
});

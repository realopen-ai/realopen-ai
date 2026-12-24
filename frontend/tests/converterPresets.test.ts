import test from "node:test";
import assert from "node:assert/strict";
import type { ConvertOptions } from "../src/api/converterClient.ts";
import {
  loadPresets,
  matchesPreset,
  PRESET_LIMIT,
  storePresets,
  withPreset,
} from "../src/lib/converterPresets.ts";

const options: ConvertOptions = {
  format: "jpeg",
  quality: "small",
  max_edge: 1280,
  bitrate: 192,
  fps: 12,
  dpi: 150,
  frame_every: 0,
  gif_seconds: 10,
  trim_start: 3,
  trim_end: 9,
  target_mb: 2,
};
function withStorage(storage: Partial<Storage>, run: () => void) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    value: storage,
    configurable: true,
  });
  try {
    run();
  } finally {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete (globalThis as Record<string, unknown>).localStorage;
  }
}

test("a saved preset comes back without the trimmed segment", () => {
  let saved: string | null = null;
  withStorage(
    {
      getItem: () => saved,
      setItem: (_key, value) => {
        saved = value;
      },
    },
    () => {
      assert.deepEqual(loadPresets(), []);
      assert.equal(
        storePresets(withPreset([], "  Web photos ", options)),
        true,
      );
      const { trim_start: _start, trim_end: _end, ...rest } = options;
      assert.deepEqual(loadPresets(), [{ name: "Web photos", options: rest }]);
    },
  );
});

test("a preset with the same name is replaced and the list stays short", () => {
  let presets = withPreset([], "Web", options);
  presets = withPreset(presets, "WEB", { ...options, format: "webp" });
  assert.deepEqual(
    presets.map((item) => [item.name, item.options.format]),
    [["WEB", "webp"]],
  );
  assert.equal(withPreset(presets, "   ", options), presets);
  for (let index = 0; index < PRESET_LIMIT + 5; index++)
    presets = withPreset(presets, `Preset ${index}`, options);
  assert.equal(presets.length, PRESET_LIMIT);
  assert.equal(presets[0].name, `Preset ${PRESET_LIMIT + 4}`);
});

test("damaged or outdated presets are ignored", () => {
  const good = withPreset([], "Good", options)[0];
  const bad = [
    null,
    { name: "x" },
    { ...good, name: "" },
    { ...good, options: { ...good.options, format: "exe" } },
    { ...good, options: { ...good.options, max_edge: 99999 } },
    { ...good, options: { ...good.options, target_mb: -1 } },
  ];
  withStorage({ getItem: () => JSON.stringify([...bad, good]) }, () =>
    assert.deepEqual(loadPresets(), [good]),
  );
  for (const text of ["{", "{}", "null"])
    withStorage({ getItem: () => text }, () =>
      assert.deepEqual(loadPresets(), []),
    );
  const setItem = () => {
    throw new Error("full");
  };
  withStorage({ setItem }, () => assert.equal(storePresets([good]), false));
});

test("a preset no longer matches once a setting is changed", () => {
  const [preset] = withPreset([], "Web", { ...options, target_mb: null });
  const current = { ...options, target_mb: undefined };
  assert.equal(matchesPreset(preset, current), true);
  assert.equal(matchesPreset(preset, { ...current, trim_start: 5 }), true);
  assert.equal(matchesPreset(preset, { ...current, quality: "high" }), false);
});

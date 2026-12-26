/** A browser without own settings starts with the latest ones of the app. */
import assert from "node:assert/strict";
import test, { afterEach, beforeEach } from "node:test";

import "./helpers/viteCompat.ts";

const storage = new Map<string, string>();
const g = globalThis as unknown as { window: unknown; fetch: unknown };
g.window = {
  localStorage: {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => void storage.set(key, value),
    removeItem: (key: string) => void storage.delete(key),
  },
};
const { useSettingsStore } = await import("../src/store/settingsStore.ts");
const { knownChoices, shareSettings } =
  await import("../src/lib/sharedSettings.ts");

const defaults = useSettingsStore.getInitialState();
let saved: Record<string, unknown>[] = [];
let stored: Record<string, unknown> | null = null;
let stop: () => void = () => {};
let answered: () => void = () => {};
const pause = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));

beforeEach(() => {
  useSettingsStore.setState(defaults);
  storage.clear();
  saved = [];
  g.fetch = async (_path: string, options?: { body: string }) => {
    if (options) saved.push(JSON.parse(options.body));
    else answered();
    return { ok: true, json: async () => ({ settings: stored }) };
  };
  answered = () => {};
});

afterEach(() => stop());

test("a new browser takes the latest choices and does not save them back", async () => {
  stored = { language: "fr", appearance: "light", completionSound: false };
  stop = await shareSettings();
  const state = useSettingsStore.getState();
  assert.equal(state.language, "fr");
  assert.equal(state.appearance, "light");
  assert.equal(state.completionSound, false);
  assert.equal(state.fontSize, "14px");
  await pause(600);
  assert.deepEqual(saved, []);
});

test("a browser with its own choices keeps them", async () => {
  useSettingsStore.getState().setLanguage("ar");
  stored = { language: "fr" };
  stop = await shareSettings();
  assert.equal(useSettingsStore.getState().language, "ar");
  await pause(600);
  assert.deepEqual(saved, []);
});

test("choices from before this existed are saved once", async () => {
  useSettingsStore.getState().setLanguage("ar");
  stored = null;
  stop = await shareSettings();
  assert.equal(saved.length, 1);
  assert.equal(saved[0].language, "ar");
  assert.equal(Object.keys(saved[0]).length, 10);
});

test("a new browser without anything to take saves nothing", async () => {
  stored = null;
  stop = await shareSettings();
  assert.deepEqual(saved, []);
});

test("changes are saved together", async () => {
  stored = null;
  stop = await shareSettings();
  useSettingsStore.getState().setFontSize("16px");
  useSettingsStore.getState().setContrast("increased");
  await pause(700);
  const last = saved.at(-1)!;
  assert.equal(last.fontSize, "16px");
  assert.equal(last.contrast, "increased");
});

test("a choice made while waiting for the answer wins", async () => {
  stored = { language: "fr" };
  answered = () => useSettingsStore.getState().setLanguage("ar");
  stop = await shareSettings();
  assert.equal(useSettingsStore.getState().language, "ar");
});

test("without the server, nothing changes", async () => {
  g.fetch = async () => {
    throw new Error("offline");
  };
  stop = await shareSettings();
  assert.equal(useSettingsStore.getState().language, "en");
});

test("unknown names and values are ignored", () => {
  assert.deepEqual(
    knownChoices({
      language: "xx",
      accentColor: "blue",
      completionSound: "yes",
      setLanguage: "en",
      toString: "x",
    }),
    { accentColor: "blue" },
  );
  for (const bad of [null, "x", 3, []]) assert.deepEqual(knownChoices(bad), {});
});

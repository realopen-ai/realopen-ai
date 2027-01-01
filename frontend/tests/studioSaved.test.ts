/** Studio drafts and presets are the same in every browser. */
import assert from "node:assert/strict";
import test, { beforeEach } from "node:test";
import { loadPresets, sharePresets } from "../src/lib/converterPresets.ts";
import { DraftLink } from "../src/lib/studioSaved.ts";

const g = globalThis as unknown as { localStorage: unknown; fetch: unknown };
const app = new Map<string, { value: unknown; version: string }>();
let count = 0;
let offline = false;
g.fetch = async (path: string, options?: { body: string }) => {
  if (offline) throw new Error("offline");
  if (!options)
    return {
      ok: true,
      json: async () => app.get(path) ?? { value: null, version: null },
    };
  const version = `v${++count}`;
  app.set(path, { value: JSON.parse(options.body).value, version });
  return { ok: true, json: async () => ({ version }) };
};
const browser = () => {
  const items = new Map<string, string>();
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
  };
};
const pause = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));

type Draft = { prompt: string };
/** The studio opened in the current browser. */
async function visit(draft: Draft, whileOpening?: Draft) {
  const page = { draft };
  const link = new DraftLink<Draft>("image-draft", draft, (d) => d.prompt, 5);
  const write = (next: Draft) => {
    page.draft = next;
    link.change(next);
  };
  const opening = link.open((saved) => write(saved as Draft));
  if (whileOpening) write(whileOpening);
  await opening;
  return { page, write, link };
}
const saved = () => app.get("/api/studio/saved/image-draft")?.value;

beforeEach(() => {
  app.clear();
  offline = false;
  g.localStorage = browser();
});

test("a draft goes on in another browser, and back", async () => {
  const [mac, phone] = [browser(), browser()];
  g.localStorage = mac;
  const first = await visit({ prompt: "" });
  await pause(20);
  assert.equal(saved(), undefined); // an empty one is not worth saving
  first.write({ prompt: "A house" });
  first.link.close(); // leaving right away still saves
  await pause();

  g.localStorage = phone;
  const second = await visit({ prompt: "" });
  assert.equal(second.page.draft.prompt, "A house");
  second.write({ prompt: "A house by the sea" });
  await pause(20);

  g.localStorage = mac;
  const third = await visit({ prompt: "A house" });
  assert.equal(third.page.draft.prompt, "A house by the sea");
});

test("what is typed while it opens is never replaced", async () => {
  app.set("/api/studio/saved/image-draft", {
    value: { prompt: "Old" },
    version: "x",
  });
  const { page } = await visit({ prompt: "" }, { prompt: "New" });
  assert.equal(page.draft.prompt, "New");
  await pause(20);
  assert.deepEqual(saved(), { prompt: "New" });
});

test("a draft from before this existed stays, and does not replace a newer one", async () => {
  app.set("/api/studio/saved/image-draft", {
    value: { prompt: "Newer" },
    version: "x",
  });
  const { page } = await visit({ prompt: "Mine" });
  await pause(20);
  assert.equal(page.draft.prompt, "Mine");
  assert.deepEqual(saved(), { prompt: "Newer" });
});

test("changes made without a connection are saved on the next visit", async () => {
  const first = await visit({ prompt: "" });
  first.write({ prompt: "One" });
  await pause(20);
  offline = true;
  first.write({ prompt: "Two" });
  await pause(20);
  first.link.close();
  offline = false;
  await visit({ prompt: "Two" });
  await pause(20);
  assert.deepEqual(saved(), { prompt: "Two" });
});

const preset = (name: string) => ({
  name,
  options: {
    format: "mp4",
    quality: "high",
    max_edge: 0,
    bitrate: 192,
    fps: 12,
    gif_seconds: 10,
  } as const,
});
const names = () => loadPresets().map((item) => item.name);

test("presets of two browsers come together once, and a deleted one stays deleted", async () => {
  const [mac, phone] = [browser(), browser()];
  mac.setItem("studio-converter-presets", JSON.stringify([preset("Web")]));
  phone.setItem(
    "studio-converter-presets",
    JSON.stringify([preset("web"), preset("Small")]),
  );
  g.localStorage = mac;
  await sharePresets();
  g.localStorage = phone;
  await sharePresets();
  assert.deepEqual(names(), ["Web", "Small"]);

  g.localStorage = mac;
  await sharePresets((all) => all.filter((item) => item.name !== "Web"));
  assert.deepEqual(names(), ["Small"]);
  g.localStorage = phone;
  await sharePresets();
  assert.deepEqual(names(), ["Small"]);
});

test("a preset saved without a connection is added later", async () => {
  await sharePresets(() => [preset("Web")]);
  offline = true;
  localStorage.setItem(
    "studio-converter-presets",
    JSON.stringify([preset("New"), preset("Web")]),
  );
  await assert.rejects(sharePresets());
  offline = false;
  await sharePresets();
  assert.deepEqual(names().sort(), ["New", "Web"]);
});

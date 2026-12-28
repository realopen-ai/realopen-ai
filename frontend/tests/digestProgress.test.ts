import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const { digestText, progressByFile } =
  await import("../src/lib/digestProgress.ts");
const { useSettingsStore } = await import("../src/store/settingsStore.ts");
const { loadLanguage } = await import("../src/i18n/index.ts");
await Promise.all([loadLanguage("fr"), loadLanguage("ar")]);

const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8");

test("every stage of the server has a text in every language", () => {
  const stages = new Set(
    [
      ...read("../../backend/app/services/retrieval/rag.py").matchAll(
        /DigestProgress\(\s*stage="(\w+)"/g,
      ),
    ].map((match) => match[1]),
  );
  assert.ok(stages.size >= 9);
  for (const language of ["en", "fr", "ar"] as const) {
    useSettingsStore.setState({ language });
    const started = digestText({ stage: "started" });
    for (const stage of stages) {
      const text = digestText({ stage, details: "Embedding 12 chunk(s)" });
      assert.doesNotMatch(text, stage === "error" ? /^$/ : /chunk|_|stage\./);
      if (stage !== "started") assert.notEqual(text, started, stage);
    }
  }
});

test("images are counted and errors are explained", () => {
  useSettingsStore.setState({ language: "fr" });
  assert.equal(
    digestText({ stage: "describing_images", details: "Image 2/5" }),
    "Analyse des images… 2/5",
  );
  for (const [stage, step] of [
    ["extracting_text", "Reading page"],
    ["extracting_text", "Reading scanned page"],
    ["embedding", "Embedding"],
  ])
    assert.match(digestText({ stage, details: `${step} 3/40` }), / 3\/40$/);
  assert.doesNotMatch(
    digestText({
      stage: "extracting_text",
      details: "Extracting text from 1/2.pdf",
    }),
    /\d/,
  );
  assert.equal(
    digestText({
      stage: "error",
      details: "Digestion failed: This file is empty.",
    }),
    "Ce fichier est vide.",
  );
});

test("each file has one line, also when two files have the same name", () => {
  const step = (filename: string, stage: string) => ({ filename, stage });
  assert.deepEqual(
    progressByFile([
      step("a.txt", "started"),
      step("b.txt", "started"),
      step("a.txt", "error"),
      step("b.txt", "done"),
      step("b.txt", "done"),
      step("a.txt", "started"),
      step("a.txt", "done"),
    ]),
    [step("a.txt", "error"), step("b.txt", "done"), step("a.txt", "done")],
  );
});

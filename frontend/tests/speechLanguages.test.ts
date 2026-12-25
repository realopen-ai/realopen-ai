import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { register } from "node:module";
import test from "node:test";
import "./helpers/viteCompat.ts";
import {
  speechLanguageName,
  speechLanguageOptions,
  speechLanguages,
} from "../src/lib/speechLanguages.ts";

test("the list is the same as the one of the backend", () => {
  const source = readFileSync(
    new URL("../../backend/app/voice/asr/languages.py", import.meta.url),
    "utf8",
  );
  const backend = [...source.matchAll(/^ {4}"([a-z]+)": "(\w+)",$/gm)];
  assert.deepEqual(
    backend.map((match) => match[1]),
    [...speechLanguages],
  );
  // Word alignment is chosen by these English names.
  for (const [, code, name] of backend)
    assert.equal(speechLanguageName(code, "en"), name);
});

test("names are in the language of the interface", () => {
  assert.equal(speechLanguageName("fr", "fr"), "Français");
  assert.equal(speechLanguageName("fr", "ar"), "الفرنسية");
  assert.equal(speechLanguageOptions("fr")[0].name, "Allemand");
});

test("speech follows the app until another language is chosen", async () => {
  const { spokenLanguage, useSettingsStore } =
    await import("../src/store/settingsStore.ts");
  assert.equal(spokenLanguage(), "en");
  useSettingsStore.getState().setLanguage("ar");
  assert.equal(spokenLanguage(), "ar");
  useSettingsStore.getState().setSpeechLanguage("de");
  assert.equal(spokenLanguage(), "de");
  useSettingsStore.getState().setSpeechLanguage("auto");
  assert.equal(spokenLanguage(), "auto");
});

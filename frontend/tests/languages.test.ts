import assert from "node:assert/strict";
import test from "node:test";
import "./helpers/viteCompat.ts";

const { loadLanguage, onLanguageLoaded, textsOf, translate } =
  await import("../src/i18n/index.ts");

test("a language is English until its texts are loaded", async () => {
  const key = "learn.loading";
  const english = textsOf("en")[key];
  assert.equal(textsOf("fr")[key], english);
  let told = 0;
  const stop = onLanguageLoaded(() => told++);
  await Promise.all([loadLanguage("fr"), loadLanguage("fr")]);
  assert.equal(told, 1);
  assert.notEqual(textsOf("fr")[key], english);
  assert.equal(textsOf("ar")[key], english);
  await loadLanguage("en");
  assert.equal(told, 1);
  stop();
});

test("a missing text falls back to English, then to its key", () => {
  assert.equal(translate({}, "learn.loading"), textsOf("en")["learn.loading"]);
  assert.equal(translate({}, "no.such.text"), "no.such.text");
});

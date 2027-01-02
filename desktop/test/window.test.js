"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");

const { destination, permitted } = require("../links.js");
const { TEXTS, language } = require("../texts.js");

const APP = "http://127.0.0.1:8000";

test("only the app itself opens in the window", () => {
  assert.equal(destination(`${APP}/studio`, APP), "app");
  assert.equal(destination(`blob:${APP}/1`, APP), "app");
  assert.equal(
    destination(`${APP}/api/connections/sign-in/0a1b/open`, APP),
    "browser",
  );
  assert.equal(destination("https://example.org/a", APP), "browser");
  assert.equal(destination("http://127.0.0.1:6767/", APP), "browser");
  assert.equal(destination("mailto:a@example.org", APP), "browser");
  for (const bad of [
    "file:///etc/passwd",
    "vscode://x",
    "javascript:alert(1)",
    "",
    "x",
  ]) {
    assert.equal(destination(bad, APP), "block", bad);
  }
  assert.equal(destination(`${APP}/`, null), "browser");
});

test("only the app may use the microphone, and nothing the camera", () => {
  assert.ok(permitted("media", APP, APP, ["audio"]));
  assert.ok(permitted("notifications", APP, APP));
  assert.ok(!permitted("media", APP, APP, ["audio", "video"]));
  assert.ok(!permitted("media", "https://example.org", APP, ["audio"]));
  assert.ok(!permitted("geolocation", APP, APP));
  assert.ok(!permitted("media", null, null, ["audio"]));
});

test("every language has every text", () => {
  for (const texts of Object.values(TEXTS)) {
    assert.deepEqual(Object.keys(texts), Object.keys(TEXTS.en));
    assert.ok(Object.values(texts).every(Boolean));
  }
  assert.equal(language(["de-DE", "fr-CA", "en"]), "fr");
  assert.equal(language(["ar-MA"]), "ar");
  assert.equal(language(["de"]), "en");
});

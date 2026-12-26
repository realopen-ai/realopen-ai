import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const browser = (...languages: string[]) =>
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { languages },
  });
const {
  formatBytes,
  modelBytes,
  formatDate,
  formatDateTime,
  formatNumber,
  formatRelative,
} = await import("../src/lib/format.ts");
const { useSettingsStore } = await import("../src/store/settingsStore.ts");

const plain = (text: string) =>
  text.replace(/[\u200e\u200f]/g, "").replace(/\s/gu, " ");
const speak = (language: "en" | "fr" | "ar") =>
  useSettingsStore.setState({ language });
const day = new Date(2025, 11, 23, 15, 5);

test("dates follow the app language, not the browser language", () => {
  browser("en-US");
  speak("en");
  assert.equal(plain(formatDate(day)), "Dec 23, 2025");
  speak("fr");
  assert.equal(plain(formatDate(day)), "23 déc. 2025");
  assert.match(plain(formatDateTime(day)), /^23 déc\. 2025.* 15:05$/);
  speak("ar");
  assert.equal(plain(formatDate(day)), "23 ديسمبر 2025");
});

test("the browser's regional variant of the app language is used", () => {
  browser("fr-FR", "en-GB");
  speak("en");
  assert.equal(plain(formatDate(day)), "23 Dec 2025");
});

test("empty and broken dates and unknown time zones do not fail", () => {
  browser("en-US");
  speak("en");
  assert.equal(formatDate(0), "—");
  assert.equal(formatDate("not a date"), "—");
  assert.equal(formatDateTime(day, "Nowhere/City"), formatDateTime(day));
  assert.match(formatDateTime("2025-12-23T15:05:00Z", "Asia/Tokyo"), /24/);
});

test("elapsed time follows the app language", () => {
  browser("en-US");
  const ago = (minutes: number) =>
    plain(formatRelative(Date.now() - minutes * 60_000 - 1000));
  speak("en");
  assert.deepEqual([0, 1, 125, 1500].map(ago), [
    "now",
    "1 minute ago",
    "2 hours ago",
    "yesterday",
  ]);
  speak("fr");
  assert.equal(ago(5), "il y a 5 minutes");
  assert.equal(formatRelative(0), "—");
});

test("sizes and numbers follow the app language", () => {
  browser("en-US");
  speak("en");
  assert.deepEqual(
    [0, 900, 1229, 1258291, 3 * 1024 ** 3].map((n) => plain(formatBytes(n))),
    ["0 B", "900 B", "1.2 KB", "1.2 MB", "3 GB"],
  );
  assert.equal(formatNumber(4000), "4,000");
  assert.equal(formatBytes(null), "—");
  assert.equal(plain(modelBytes(5_200_000_000)), "5.2 GB");
  assert.equal(modelBytes(null), "—");
  speak("fr");
  assert.equal(plain(formatBytes(1258291)), "1,2 Mo");
  assert.equal(plain(formatBytes(129)), "129 o");
  assert.equal(plain(modelBytes(5_200_000_000)), "5,2 Go");
  assert.equal(plain(formatNumber(4000)), "4 000");
  speak("ar");
  assert.equal(plain(formatBytes(1258291)), "1.2 م.ب");
});

test("no component formats dates or numbers in the browser language", () => {
  const root = new URL("../src/components/", import.meta.url);
  for (const file of readdirSync(root, { recursive: true }) as string[]) {
    if (!file.endsWith(".tsx")) continue;
    assert.doesNotMatch(
      readFileSync(new URL(file, root), "utf8"),
      /\.toLocale(Date|Time)?String\(/,
      file,
    );
  }
});

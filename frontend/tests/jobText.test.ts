import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const { jobText } = await import("../src/lib/jobText.ts");
const { useSettingsStore } = await import("../src/store/settingsStore.ts");
const { loadLanguage } = await import("../src/i18n/index.ts");
await Promise.all([loadLanguage("fr"), loadLanguage("ar")]);
const fr = JSON.parse(
  readFileSync(new URL("../src/i18n/locales/fr.json", import.meta.url), "utf8"),
);

test("job progress and failures follow the interface language", () => {
  useSettingsStore.setState({ language: "fr" });
  for (const [message, key] of [
    ["Waiting for the image worker", "job.waiting"],
    ["Preparing isolated image generation environment", "job.tools"],
    ["Downloading Q8 image model", "job.download"],
    ["Downloading ESRGAN upscaler", "job.downloadUpscaler"],
    ["Loading MLX image model", "job.load"],
    ["Generating image", "job.image"],
    ["Generating video · Decoding video", "job.decode"],
    ["Preparing video", "job.prepareVideo"],
    ["Preparing video generation", "job.prepare"],
    ["Transcript ready", "job.transcriptReady"],
    [
      "The runtime restarted before this job finished. Retry the job.",
      "job.restarted",
    ],
    ["Cancelled", "job.cancelled"],
    [
      "Cancelled. Downloaded data may be reused when retried.",
      "job.downloadCancelled",
    ],
    ["pulling manifest", "job.download"],
    ["Installed and ready for Lens indexing.", "job.ready"],
    [
      "There is not enough free GPU memory. Close other model tasks and retry.",
      "job.lowMemory",
    ],
    [
      "The image generation runtime is incomplete. Rerun image generation setup.",
      "job.imageSetup",
    ],
  ])
    assert.equal(jobText(message), fr[key], message);
});

test("steps and parts keep their numbers", () => {
  useSettingsStore.setState({ language: "fr" });
  assert.equal(
    jobText("Generating frame motion · 3/8"),
    `${fr["job.frames"]} · 3/8`,
  );
  assert.equal(
    jobText("Verifying local Klein weights (2/5)"),
    `${fr["job.check"]} · 2/5`,
  );
  assert.equal(
    jobText("Generating segment 2 of 3 · Generating frame motion · 3/8"),
    `Partie 2 sur 3 · ${fr["job.frames"]} · 3/8`,
  );
  assert.equal(jobText("Saved segment 1 of 3"), "Partie 1 sur 3 enregistrée");
});

test("unknown messages are kept and empty ones stay empty", () => {
  assert.equal(jobText("Disk 3 is full"), "Disk 3 is full");
  assert.equal(jobText(""), "");
  useSettingsStore.setState({ language: "en" });
});

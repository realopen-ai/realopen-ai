import assert from "node:assert/strict";
import test from "node:test";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const { conversationMarkdown, exportFilename } =
  await import("../src/lib/conversationExport.ts");
const { useSettingsStore } = await import("../src/store/settingsStore.ts");
const { loadLanguage } = await import("../src/i18n/index.ts");
type Messages = Parameters<typeof conversationMarkdown>[1];

const base = { isStreaming: false, createdAt: Date.UTC(2026, 11, 24, 12) };

test("an exported chat has the words of both sides and nothing internal", async () => {
  useSettingsStore.setState({ language: "fr" });
  await loadLanguage("fr");
  const text = conversationMarkdown("Mon\nplan", [
    { ...base, id: "0", role: "system", content: "Hidden rules" },
    {
      ...base,
      id: "1",
      role: "user",
      content: "Fais un tableau",
      hasDocument: true,
      documentCount: 2,
    },
    {
      ...base,
      id: "2",
      role: "assistant",
      content: "ignored",
      blocks: [
        { id: "a", type: "thinking", content: "Hidden thought" },
        { id: "b", type: "text", content: "Voici :" },
        { id: "c", type: "text", content: "Hidden helper", agent: "coder" },
        { id: "d", type: "text", content: "| A |\n|---|\n| 1 |" },
      ],
      deliverables: [{ filename: "Ventes.xlsx" }],
    },
    { ...base, id: "3", role: "assistant", content: "" },
  ] as unknown as Messages);
  assert.ok(text.startsWith("# Mon plan\n\n---\n\n**Vous** · "));
  assert.ok(text.includes("Fais un tableau\n\n_Documents joints : 2_"));
  assert.ok(text.includes("Voici :\n\n| A |\n|---|\n| 1 |"));
  assert.ok(text.endsWith("Fichiers :\n\n- Ventes.xlsx\n"));
  assert.doesNotMatch(text, /Hidden|ignored/);
  assert.equal(text.match(/^---$/gm)?.length, 2);
});

test("file names are safe and keep their language", () => {
  assert.equal(exportFilename("خطة: 1/2?"), "خطة 1 2.md");
  assert.equal(exportFilename(" ..Budget v1.2. "), "Budget v1.2.md");
  assert.equal(exportFilename("///"), "conversation.md");
  assert.equal([...exportFilename("é".repeat(300))].length, 83);
});

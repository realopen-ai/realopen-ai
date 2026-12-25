/**
 * Keeps the pages alike. When one of these fails, use the shared piece it
 * names instead of styling a new one.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../src/", import.meta.url);
const files = readdirSync(root, { recursive: true, encoding: "utf8" })
  .map((path) => path.replaceAll("\\", "/"))
  .filter((path) => path.endsWith(".tsx"))
  .map((path) => ({ path, text: readFileSync(new URL(path, root), "utf8") }));

function offenders(pattern: RegExp, allowed: string[] = []): string[] {
  return files.flatMap(({ path, text }) =>
    allowed.some((name) => path.endsWith(name))
      ? []
      : text
          .split("\n")
          .flatMap((line, index) =>
            pattern.test(line) ? [`${path}:${index + 1}`] : [],
          ),
  );
}

test("choices use ui/select, not the system menu", () => {
  assert.deepEqual(offenders(/<(select|datalist)\b/), []);
});

test("dates, times and colors use the app's own controls", () => {
  assert.deepEqual(
    offenders(/type="(date|time|datetime-local|month|week|color)"/),
    [],
  );
});

test("search fields use SearchField from ui/Toolbar", () => {
  assert.deepEqual(
    // The media picker and the global search are dialogs of their own.
    offenders(/type="search"/, [
      "ui/Toolbar.tsx",
      "studio/MediaPicker.tsx",
      "layout/GlobalSearchDialog.tsx",
    ]),
    [],
  );
});

test("text fields take their look from ui/field", () => {
  assert.deepEqual(
    offenders(
      // Buttons have a hover state; fields do not.
      /^(?!.*hover:).*"[^"]*\brounded(-\w+)?\b[^"]*\bborder-(border|input)\b[^"]*\bbg-(background|transparent)\b[^"]*\bpx-[^"]*\b(outline-none|focus:(border|ring))/,
      [
        "ui/button.tsx",
        "ui/select.tsx",
        "layout/ConversationItem.tsx",
        "layout/GlobalSearchDialog.tsx",
        "studio/TrimControls.tsx",
      ],
    ),
    [],
  );
});

test("page titles come from PageHeader", () => {
  assert.deepEqual(
    offenders(/<h1\b/, [
      "ui/primitives.tsx",
      // Full-screen views with their own compact header.
      "learn/NotebookWorkspace.tsx",
      "learn/QuizSession.tsx",
      "learn/StudySession.tsx",
      "setup/SetupWizard.tsx",
      "workspace/WorkspacePage.tsx",
      "chat/MessageBubble.tsx",
    ]),
    [],
  );
});

test("text is never smaller than 11px", () => {
  assert.deepEqual(offenders(/text-\[([0-9]|10)(\.\d+)?px\]/), []);
});

test("scrolling pages keep room for their scrollbar", () => {
  const pages = [
    "learn/LearnFrame.tsx",
    "brain/BrainPage.tsx",
    "workspace/WorkspacePage.tsx",
    "layout/AppLayout.tsx",
  ];
  for (const page of pages) {
    const file = files.find(({ path }) => path.endsWith(page));
    assert.ok(file, page);
    assert.match(file.text, /\[scrollbar-gutter:stable\]/, page);
  }
});

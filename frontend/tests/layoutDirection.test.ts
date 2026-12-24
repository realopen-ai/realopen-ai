import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../src/", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, root), "utf8");

// Media, code and freely placed windows keep the same sides in every language.
const FIXED_SIDES = [
  "components/chat/ImageViewer.tsx",
  "components/chat/VoiceCallPanel.tsx",
  "components/studio/TrimControls.tsx",
  "components/studio/VideoCropEditor.tsx",
  "components/ui/sheet.tsx",
];
const ONE_SIDED =
  /(?<=[\s"'`:])-?(?:(?:ml|mr|pl|pr)-[\d.]+|(?:ml|mr)-auto|(?:left|right)-[\d.]+(?!\/)|text-(?:left|right)|border-[lr])(?=[\s"'`])/;

test("styles follow the reading direction", () => {
  const found: string[] = [];
  for (const entry of readdirSync(root, { recursive: true })) {
    const path = String(entry).replaceAll("\\", "/");
    if (!path.endsWith(".tsx") || FIXED_SIDES.includes(path)) continue;
    read(path)
      .split("\n")
      .forEach((line, index) => {
        if (line.includes('dir="ltr"') || line.includes("font-mono")) return;
        const match = line.match(ONE_SIDED);
        if (match) found.push(`${path}:${index + 1} ${match[0]}`);
      });
  }
  assert.deepEqual(found, [], "use ms/me, ps/pe, start/end instead");
});

test("menus, tabs and side panels get the direction of the interface", () => {
  for (const name of ["dropdown-menu", "tabs", "scroll-area", "sheet"])
    assert.match(read(`components/ui/${name}.tsx`), /useDirection\(\)/, name);
});

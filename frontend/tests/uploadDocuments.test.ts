import assert from "node:assert/strict";
import test from "node:test";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const { uploadDocuments } = await import("../src/lib/uploadDocuments.ts");

test("a document that fails does not stop the others", async () => {
  const files = ["a.pdf", "bad.pdf", "cut.pdf", "gone.pdf", "b.pdf"].map(
    (name) => new File(["x"], name),
  );
  const started: string[] = [];
  const added: string[] = [];
  const failed = await uploadDocuments(files, {
    scope: "public",
    upload: async (file, { onDone, onError }) => {
      if (file.name === "bad.pdf") onError?.("This file is empty.");
      else if (file.name !== "cut.pdf")
        onDone?.({ id: file.name } as Parameters<
          NonNullable<typeof onDone>
        >[0]);
    },
    onStart: (file) => started.push(file.name),
    onAdded: ({ id }) => {
      if (id === "gone.pdf") throw new Error("Failed to fetch");
      added.push(id);
    },
  });
  assert.equal(started.length, 5);
  assert.deepEqual(added, ["a.pdf", "b.pdf"]);
  assert.deepEqual(
    failed.map(({ file }) => file.name),
    ["bad.pdf", "cut.pdf", "gone.pdf"],
  );
  assert.ok(failed.every(({ message }) => message));
});

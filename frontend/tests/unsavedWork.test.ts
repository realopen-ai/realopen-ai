import { chatDrafts } from "../src/lib/chatDrafts.ts";
import assert from "node:assert/strict";
import test from "node:test";
import {
  forgetWorkspaceEdits,
  formDraft,
  hasUnsavedWork,
  transcriptDraft,
  unsavedEdits,
  unsavedForms,
  unsavedNotes,
  unsavedSkill,
  unsavedTranscripts,
} from "../src/lib/unsavedWork.ts";

test("unsaved files and skills are known until saved or deleted", () => {
  assert.equal(hasUnsavedWork(), false);
  unsavedEdits.set("a:notes.md", "x");
  unsavedEdits.set("ab:notes.md", "y");
  forgetWorkspaceEdits("a");
  assert.deepEqual([...unsavedEdits.keys()], ["ab:notes.md"]);
  assert.equal(hasUnsavedWork(), true);
  unsavedEdits.clear();
  assert.equal(hasUnsavedWork(), false);

  const draft = {
    name: "Tea",
    description: "",
    roles: [],
    enabled: true,
    content: "",
  };
  unsavedSkill.current = { id: null, original: "", draft };
  assert.equal(hasUnsavedWork(), true);
  unsavedSkill.current = null;
  assert.equal(hasUnsavedWork(), false);
});

test("transcript changes come back only for the version they were made on", () => {
  unsavedTranscripts.set("t", { base: "helo", text: "hello" });
  assert.equal(hasUnsavedWork(), true);
  assert.equal(transcriptDraft("t", "helo")?.text, "hello");
  assert.equal(transcriptDraft("t", "made again"), undefined);
  assert.equal(transcriptDraft("other", "helo"), undefined);
  unsavedTranscripts.clear();
  assert.equal(hasUnsavedWork(), false);
});

test("a note left without saving is unsaved work", () => {
  unsavedNotes.set("n", { title: "Tea", content: "" });
  assert.equal(hasUnsavedWork(), true);
  unsavedNotes.clear();
  assert.equal(hasUnsavedWork(), false);
});

test("a form gets its unsaved content back, unless it was saved since", () => {
  unsavedForms.set("project:a", { base: "1", content: '{"name":"Tea"}' });
  assert.equal(hasUnsavedWork(), true);
  assert.deepEqual(formDraft("project:a", "1"), { name: "Tea" });
  assert.equal(formDraft("project:a", "2"), undefined);
  assert.equal(formDraft("project:b", "1"), undefined);
  unsavedForms.clear();
  assert.equal(hasUnsavedWork(), false);
});

test("files attached to an unsent message are unsaved work, its text is not", () => {
  chatDrafts.set("a", { input: "kept by itself", attachments: [] });
  assert.equal(hasUnsavedWork(), false);
  chatDrafts.set("a", {
    input: "",
    attachments: [{ file: new File(["x"], "x.txt"), type: "document" }],
  });
  assert.equal(hasUnsavedWork(), true);
  chatDrafts.set("a", { input: "", attachments: [] });
  assert.equal(hasUnsavedWork(), false);
});

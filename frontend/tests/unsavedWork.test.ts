import assert from "node:assert/strict";
import test from "node:test";
import {
  forgetWorkspaceEdits,
  hasUnsavedWork,
  unsavedEdits,
  unsavedSkill,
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

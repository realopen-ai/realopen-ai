import assert from "node:assert/strict";
import test from "node:test";
import { toolActivity } from "../src/lib/toolActivity.ts";

test("a saved plan or a document search is not called code or a file", () => {
  assert.equal(
    toolActivity({ type: "code_exec", toolName: "update_plan" }),
    "plan",
  );
  assert.equal(
    toolActivity({ type: "file_read", title: "Searching documents" }),
    "documents",
  );
  assert.equal(
    toolActivity({ type: "code_exec", title: "Running command" }),
    "command",
  );
});

test("ordinary calls keep the label of their type", () => {
  assert.equal(
    toolActivity({ type: "file_read", toolName: "read_file" }),
    null,
  );
  assert.equal(
    toolActivity({ type: "code_exec", title: "Running code" }),
    null,
  );
  // A tool of another type may have a title that starts the same way.
  assert.equal(
    toolActivity({ type: "websearch", title: "Searching documents" }),
    null,
  );
});

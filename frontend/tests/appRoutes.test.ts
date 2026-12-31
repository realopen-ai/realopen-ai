import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  brainTabPath,
  legacyStudioUrl,
  getBrainRoute,
  getWorkspaceSection,
  isBrainRoute,
  isStudioRoute,
  isWorkspaceRoute,
  workspaceSectionPath,
} from "../src/lib/appRoutes.ts";

test("recognizes Brain routes and restores nested tab state", () => {
  assert.equal(isBrainRoute("/brain"), true);
  assert.equal(isBrainRoute("/brain/history"), true);
  assert.equal(isBrainRoute("/workspace"), false);
  assert.deepEqual(getBrainRoute("/brain"), {
    tab: "memories",
    itemId: null,
  });
  assert.deepEqual(getBrainRoute("/brain/history"), {
    tab: "history",
    itemId: null,
  });
  assert.deepEqual(getBrainRoute("/brain/connections/abc"), {
    tab: "connections",
    itemId: "abc",
  });
  assert.deepEqual(getBrainRoute("/brain/tools/use_websearch"), {
    tab: "tools",
    itemId: "use_websearch",
  });
});

test("builds canonical Brain tab URLs", () => {
  assert.equal(brainTabPath("memories"), "/brain");
  assert.equal(brainTabPath("skills"), "/brain/skills");
});

test("recognizes and restores Workspace section routes", () => {
  assert.equal(isWorkspaceRoute("/workspace"), true);
  assert.equal(isWorkspaceRoute("/workspace/sandboxes"), true);
  assert.equal(isWorkspaceRoute("/brain"), false);
  assert.equal(getWorkspaceSection("/workspace"), null);
  assert.equal(getWorkspaceSection("/workspace/sandboxes"), "sandboxes");
  assert.equal(workspaceSectionPath("documents"), "/workspace/documents");
  assert.equal(getWorkspaceSection("/workspace/images"), "images");
  assert.equal(workspaceSectionPath("images"), "/workspace/images");
});

test("recognizes the standalone Studio route", () => {
  assert.equal(isStudioRoute("/studio"), true);
  assert.equal(isStudioRoute("/studio/details"), true);
  assert.equal(isWorkspaceRoute("/studio"), false);
  assert.equal(isStudioRoute("/workspace/images"), false);
});

test("old generation links open Studio while library searches stay in Workspace", () => {
  assert.equal(
    legacyStudioUrl("/workspace/images", "?generation=saved"),
    "/studio?generation=saved",
  );
  assert.equal(legacyStudioUrl("/workspace/images", "?q=cat"), null);
});

test("every Brain tab has a page", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  for (const tab of [
    "memories",
    "history",
    "skills",
    "tools",
    "connections",
    "models",
  ] as const)
    assert.ok(app.includes(`path="${brainTabPath(tab)}"`), tab);
});

import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { parsers } from "prettier/plugins/typescript";
import { DialogRequests } from "../src/lib/appDialogs.ts";

test("confirmation waits for an explicit decision and only resolves the matching request", async () => {
  const dialogs = new DialogRequests();
  let settled = false;
  const decision = dialogs
    .ask("Delete this image?", { danger: true })
    .then((value) => {
      settled = true;
      return value;
    });
  await Promise.resolve();
  assert.equal(settled, false);
  const request = dialogs.snapshot()!;
  dialogs.answer(request.id + 1, true);
  assert.equal(dialogs.snapshot()?.id, request.id);
  dialogs.answer(request.id, false);
  assert.equal(await decision, false);
  assert.equal(dialogs.snapshot(), null);
});
test("queued dialogs preserve their messages and cannot reuse a previous confirmation", async () => {
  const dialogs = new DialogRequests();
  const first = dialogs.ask("First");
  const second = dialogs.ask("Second");
  const id = dialogs.snapshot()!.id;
  dialogs.answer(id, true);
  assert.equal(await first, true);
  assert.equal(dialogs.snapshot()?.message, "Second");
  dialogs.answer(id, true);
  assert.equal(dialogs.snapshot()?.message, "Second");
  dialogs.dismissAll();
  assert.equal(await second, false);
});
test("dialog subscriptions clean up without leaving pending destructive actions", async () => {
  const dialogs = new DialogRequests();
  let notifications = 0;
  const unsubscribe = dialogs.subscribe(() => notifications++);
  const decision = dialogs.ask("Delete?");
  unsubscribe();
  dialogs.dismissAll();
  assert.equal(await decision, false);
  assert.equal(notifications, 1);
});
test("application sources never invoke native alert or confirm popups", () => {
  const violations: string[] = [];
  function visitDirectory(directory: string) {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const path = join(directory, entry.name);
      if (entry.isDirectory()) {
        visitDirectory(path);
        continue;
      }
      if (!/\.[jt]sx?$/.test(path)) continue;
      const source = parsers.typescript.parse(readFileSync(path, "utf8"), {
        filepath: path,
      });
      function visit(node: any) {
        if (!node || typeof node !== "object") return;
        if (node.type === "CallExpression") {
          const expression = node.callee;
          let name: string | undefined;
          if (expression.type === "Identifier") name = expression.name;
          else if (
            expression.type === "MemberExpression" &&
            expression.object.type === "Identifier" &&
            ["window", "globalThis", "self"].includes(expression.object.name)
          ) {
            name = expression.computed
              ? expression.property.value
              : expression.property.name;
          }
          if (name === "alert" || name === "confirm")
            violations.push(`${path}:${node.loc.start.line}`);
        }
        for (const value of Object.values(node)) {
          if (Array.isArray(value)) value.forEach(visit);
          else if (value && typeof value === "object") visit(value);
        }
      }
      visit(source);
    }
  }
  visitDirectory(new URL("../src", import.meta.url).pathname);
  assert.deepEqual(
    violations,
    [],
    "Use in-app dialogs instead: " + violations.join(", "),
  );
});

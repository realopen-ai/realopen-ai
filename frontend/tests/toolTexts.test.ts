import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";

test("every tool has a name and a description written for people", () => {
  const tools = new URL("../../backend/app/agent/tools/", import.meta.url);
  const names = readdirSync(tools)
    .filter((file) => file.endsWith(".py"))
    .flatMap((file) =>
      [
        ...readFileSync(new URL(file, tools), "utf8").matchAll(
          /^class \w+Tool\(.*\n(?:(?!^class ).*\n)*?    name = "(\w+)"/gm,
        ),
      ].map((match) => match[1]),
    );
  assert.ok(names.length > 15);
  const en = JSON.parse(
    readFileSync(
      new URL("../src/i18n/locales/en.json", import.meta.url),
      "utf8",
    ),
  );
  assert.deepEqual(
    names.filter(
      (name) =>
        !en[`brain.tools.name.${name}`] || !en[`brain.tools.about.${name}`],
    ),
    [],
  );
});

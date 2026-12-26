import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { newId } from "../src/lib/insecurePage.ts";

test("ids look like those of the browser and differ", () => {
  const ids = Array.from({ length: 200 }, newId);
  assert.equal(new Set(ids).size, 200);
  for (const id of ids)
    assert.match(
      id,
      /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/,
    );
});

test("features that plain http pages lack go through insecurePage", () => {
  const root = new URL("../src/", import.meta.url);
  const found = readdirSync(root, { recursive: true, encoding: "utf8" })
    .map((path) => path.replaceAll("\\", "/"))
    .filter((path) => /\.tsx?$/.test(path) && path !== "lib/insecurePage.ts")
    .filter((path) =>
      /crypto\.randomUUID|clipboard\s*\.writeText/.test(
        readFileSync(new URL(path, root), "utf8"),
      ),
    );
  assert.deepEqual(found, []);
});

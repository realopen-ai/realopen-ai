import assert from "node:assert/strict";
import test from "node:test";
import { plainExcerpt } from "../src/lib/plainExcerpt.ts";

test("note excerpts read as plain text", () => {
  assert.equal(
    plainExcerpt("# Cells ## Overview **Mitosis** makes `two` cells"),
    "Cells Overview Mitosis makes two cells",
  );
  assert.equal(
    plainExcerpt("- one\n- two\nSee [the book](https://x.test/a)"),
    "one two See the book",
  );
  assert.equal(plainExcerpt("| A | B |\n|---|---|\n| 1 | 2 |"), "A B 1 2");
  assert.equal(
    plainExcerpt("Run ```js const a = 1; ``` then stop"),
    "Run const a = 1; then stop",
  );
});

test("note excerpts keep ordinary punctuation", () => {
  assert.equal(
    plainExcerpt("C# and 5 * 3 - 2, snake_case, 2026-12-25"),
    "C# and 5 * 3 - 2, snake_case, 2026-12-25",
  );
});

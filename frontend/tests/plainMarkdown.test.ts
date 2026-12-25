import assert from "node:assert/strict";
import test from "node:test";
import { plainMarkdown } from "../src/lib/plainMarkdown.ts";

test("marks are removed and the text is kept", () => {
  for (const [markdown, text] of [
    ["**Bold**, *it*, ***both*** and ~~old~~", "Bold, it, both and old"],
    ["5 * 3 * 2 = 30", "5 * 3 * 2 = 30"],
    ["2 ** 3", "2 ** 3"],
    ["snake_case_name, _this_ and __that__", "snake_case_name, this and that"],
    ["x > 5 in C#", "x > 5 in C#"],
    ["## Title\n> Quote", "Title\nQuote"],
    ["- [x] Done\n* Star\n+ Plus", "Done\nStar\nPlus"],
    ["See [the page](https://example.com/a_b)", "See the page"],
    ["Run `npm test`", "Run npm test"],
    ["array[0] and [1]", "array[0] and [1]"],
    ["**النتيجة** جيدة", "النتيجة جيدة"],
  ])
    assert.equal(plainMarkdown(markdown), text);
});

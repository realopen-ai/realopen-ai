import assert from "node:assert/strict";
import test from "node:test";
import { textDirection } from "../src/lib/textDirection.ts";

test("text is shown in the direction of its language", () => {
  assert.equal(textDirection("كيف حالك؟"), "rtl");
  assert.equal(textDirection("Où est la gare ?"), "ltr");
  assert.equal(textDirection("שלום"), "rtl");
});

test("an Arabic answer may start with or hold English names", () => {
  assert.equal(textDirection("Docker هو أداة لتشغيل التطبيقات"), "rtl");
  assert.equal(textDirection("## Python\nلغة برمجة سهلة التعلم"), "rtl");
  assert.equal(
    textDirection("The word مرحبا means hello in Arabic, and it is common."),
    "ltr",
  );
});

test("code and links do not decide the direction", () => {
  const code = "```python\nprint('a long line of code in English')\n```";
  assert.equal(textDirection(`شغل هذا:\n${code}`), "rtl");
  assert.equal(textDirection(`شغل هذا:\n${code.slice(0, -4)}`), "rtl");
  assert.equal(
    textDirection("المصدر [هنا](https://example.com/a/very/long/address)"),
    "rtl",
  );
});

test("text without letters follows the interface", () => {
  for (const text of ["", "123 + 4", undefined, null, "```js\nlet a\n```"])
    assert.equal(textDirection(text), undefined);
});

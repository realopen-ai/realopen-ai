import assert from "node:assert/strict";
import test from "node:test";
import { answerLink } from "../src/lib/answerLink.ts";

const page = "http://localhost:5173/chat-1";

test("links to other websites open beside the app", () => {
  assert.equal(answerLink("https://example.org/a?b=1", page), "outside");
  assert.equal(answerLink("//example.org/a", page), "outside");
  assert.equal(answerLink("http://localhost:8080/", page), "outside");
});

test("the app's own links, footnotes and mail addresses stay normal", () => {
  for (const href of [
    "/api/reports/1/download",
    "http://localhost:5173/x",
    "#user-content-fn-1",
    "mailto:a@example.org",
  ])
    assert.equal(answerLink(href, page), "app", href);
});

test("invented file links are only text", () => {
  for (const href of [
    undefined,
    "",
    "file:///Users/me/invoices.xlsx",
    "sandbox:/mnt/data/report.xlsx",
    "invoices.xlsx",
    "./report.pdf",
    "javascript:alert(1)",
    "C:\\files\\a.xlsx",
    "http://",
  ])
    assert.equal(answerLink(href, page), "none", String(href));
});

import assert from "node:assert/strict";
import test from "node:test";
import { outsideImageHost } from "../src/lib/outsideImage.ts";

test("only images of the app itself load without asking", () => {
  const page = "http://localhost:5173/some-chat";
  for (const [src, host] of [
    ["/api/images/1", null],
    ["http://localhost:5173/api/images/1", null],
    ["data:image/png;base64,AAAA", null],
    ["https://evil.example/a.png?q=secret", "evil.example"],
    ["//evil.example/a.png", "evil.example"],
    ["\\\\evil.example/a.png", "evil.example"],
    ["http://localhost:8080/a.png", "localhost:8080"],
    ["http://localhost:5173@evil.example/a.png", "evil.example"],
    ["https://", "https://"],
  ] as const)
    assert.equal(outsideImageHost(src, page), host, src);
});

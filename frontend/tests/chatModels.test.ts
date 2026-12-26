import assert from "node:assert/strict";
import test from "node:test";
import { chatModelGroups, isEmbeddingModel } from "../src/lib/chatModels.ts";

test("the chat picker groups models and leaves out those that cannot chat", () => {
  const models = [
    { id: "moondream:1.8b", type: "vision" },
    { id: "qwen3:4b", type: "chat" },
    { id: "nomic-embed-text:v1.5", type: "embedding" },
    { id: "bge-m3:latest", type: "bert" },
    { id: "qwen3-embedding:0.6b", type: "qwen3" },
    { id: "diffusers:sdxl", type: "chat" },
    { id: "flux", type: "image" },
    { id: "gemma3:4b", type: "gemma3" },
    { id: "unknown" },
  ];
  assert.deepEqual(
    chatModelGroups(models).map(([group, list]) => [
      group,
      list.map((m) => m.id),
    ]),
    [
      ["chat", ["qwen3:4b"]],
      ["vision", ["moondream:1.8b"]],
      ["other", ["gemma3:4b", "unknown"]],
    ],
  );
  assert.deepEqual(chatModelGroups([]), []);
  assert.equal(isEmbeddingModel({ id: "llama3.2:3b", type: "llama" }), false);
});

test("a model that has two jobs is listed once, under its first", () => {
  const models = [
    { id: "small", type: "chat", role: "default" },
    { id: "coder", type: "chat", role: "default_coder" },
    { id: "small", type: "chat", role: "default_utility" },
  ];
  assert.deepEqual(chatModelGroups(models), [["chat", models.slice(0, 2)]]);
});

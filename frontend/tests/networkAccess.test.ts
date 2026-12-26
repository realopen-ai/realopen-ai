import assert from "node:assert/strict";
import test from "node:test";
import { networkAccessChanged } from "../src/api/networkClient.ts";

const closed = {
  available: true,
  open: false,
  addresses: [],
  changing: false,
  error: "",
};

function answers(...steps: (object | "down")[]) {
  const original = globalThis.fetch;
  globalThis.fetch = (async () => {
    const step = steps.length > 1 ? steps.shift()! : steps[0];
    if (step === "down") throw new TypeError("Failed to fetch");
    return new Response(JSON.stringify(step));
  }) as typeof fetch;
  return () => (globalThis.fetch = original);
}

test("a change waits while the page's own server restarts", async () => {
  const open = { ...closed, open: true, addresses: ["http://192.168.1.5"] };
  const restore = answers({ ...closed, changing: true }, "down", "down", open);
  try {
    assert.deepEqual(await networkAccessChanged(true, { pause: 1 }), open);
  } finally {
    restore();
  }
});

test("a failed change and a server that stays away end the wait", async () => {
  const failed = { ...closed, error: "Docker failed" };
  let restore = answers(failed);
  try {
    assert.deepEqual(await networkAccessChanged(true, { pause: 1 }), failed);
  } finally {
    restore();
  }
  restore = answers("down");
  try {
    assert.equal(
      await networkAccessChanged(true, { pause: 1, tries: 3 }),
      null,
    );
  } finally {
    restore();
  }
});

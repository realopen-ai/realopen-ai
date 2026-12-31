import assert from "node:assert/strict";
import test from "node:test";

import "./helpers/viteCompat.ts";
import { answerApproval } from "../src/api/approvalsClient.ts";
import { persistedToolCallDetails } from "../src/store/toolCallPersistence.ts";

const { dispatchAgentEvent } = await import("../src/api/stream.ts");

const approval = {
  service: "Calendar",
  action: "Create event",
  details: '{ "title": "Lunch" }',
  status: "waiting" as const,
};

test("the answer to a question reaches the call that is already shown", () => {
  const calls = new Map<string, Record<string, unknown>>();
  const callbacks = {
    onToolCallStart: (call: { id: string }) => {
      if (!calls.has(call.id)) calls.set(call.id, { ...call });
    },
    onToolCallUpdate: (id: string, updates: object) => {
      if (calls.has(id)) Object.assign(calls.get(id)!, updates);
    },
  };
  const send = (status: string, extra: object) =>
    dispatchAgentEvent(
      {
        event: "tool_call",
        tool_call: {
          id: "tc-1",
          type: "tool_access",
          status,
          title: "Calling send",
          startedAt: 1000,
          approval: { ...approval, ...extra },
        },
      } as never,
      callbacks as never,
    );

  send("running", { id: "question" });
  assert.deepEqual(calls.get("tc-1")!.approval, {
    ...approval,
    id: "question",
  });
  send("running", { status: "once" });
  assert.equal(calls.get("tc-1")!.status, "running");
  assert.deepEqual(calls.get("tc-1")!.approval, {
    ...approval,
    status: "once",
  });
  send("warning", { status: "denied" });
  assert.equal(calls.get("tc-1")!.status, "warning");
  assert.equal(
    (calls.get("tc-1")!.approval as { status: string }).status,
    "denied",
  );
});

test("what was asked survives reload", () => {
  assert.deepEqual(persistedToolCallDetails({ approval }), { approval });
});

test("a closed question is told apart from a failed answer", async (t) => {
  let status = 204;
  const requests: [string, string][] = [];
  t.mock.method(globalThis, "fetch", async (url: string, init: RequestInit) => {
    requests.push([url, String(init.body)]);
    return new Response(null, { status });
  });
  assert.equal(await answerApproval("a/b", "once"), true);
  assert.deepEqual(requests, [
    ["/api/approvals/a%2Fb", JSON.stringify({ decision: "once" })],
  ]);
  status = 404;
  assert.equal(await answerApproval("x", "always"), false);
  status = 500;
  await assert.rejects(answerApproval("x", "denied"));
});

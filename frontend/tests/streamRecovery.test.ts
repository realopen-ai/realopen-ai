import assert from "node:assert/strict";
import test from "node:test";
import "./helpers/viteCompat.ts";
import { installFetch, sseResponse } from "./helpers/fetchMock.ts";
const {
  streamChat,
  streamChatWithFiles,
  resumeChatStream,
  stopActiveStream,
  hasActiveStream,
} = await import("../src/api/stream.ts");

const frame = (id: number, event: unknown) =>
  `id: ${id}\ndata: ${JSON.stringify(event)}\n\n`;
const tick = () => new Promise<void>((resolve) => setImmediate(resolve));
function recorder() {
  const tokens: string[] = [],
    thinking: string[] = [],
    errors: string[] = [],
    activities: boolean[] = [];
  let done = 0,
    started = 0;
  return {
    tokens,
    thinking,
    errors,
    activities,
    get done() {
      return done;
    },
    get started() {
      return started;
    },
    callbacks: {
      onToken(token: string) {
        tokens.push(token);
      },
      onThinkingStart() {
        started++;
      },
      onThinkingToken(token: string) {
        thinking.push(token);
      },
      onThinkingDone() {},
      onGenerationDone() {},
      onToolCallStart() {},
      onToolCallUpdate() {},
      onAgentActivity(_activity: unknown, active: boolean) {
        activities.push(active);
      },
      onDone() {
        done++;
      },
      onError(error: string) {
        errors.push(error);
      },
    },
  };
}

test("active SSE survives more than 30 minutes and subsequent compaction timeout recovery", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const received = recorder();
  let body!: ReadableStreamDefaultController<Uint8Array>;
  const encoder = new TextEncoder();
  const response = new Response(
    new ReadableStream<Uint8Array>({
      start(c) {
        body = c;
      },
    }),
  );
  const mock = installFetch(() => response);
  const running = streamChat([], "coder", received.callbacks, {
    conversationId: "long",
  });
  try {
    body.enqueue(
      encoder.encode(
        frame(1, {
          event: "agent_activity",
          activity: "context_compaction",
          active: true,
        }),
      ),
    );
    await tick();
    for (let i = 0; i < 4; i++) {
      t.mock.timers.tick(9 * 60 * 1000);
      body.enqueue(encoder.encode(": keep-alive\n\n"));
      await tick();
    }
    assert.deepEqual(received.errors, []);
    assert.equal(received.done, 0);
    body.enqueue(
      encoder.encode(
        frame(2, {
          event: "agent_activity",
          activity: "context_compaction",
          active: false,
        }) +
          frame(3, { event: "thinking_start", agent: "coder", round: 18 }) +
          frame(4, {
            event: "thinking",
            thinking: "Continue after a recoverable summary timeout",
          }) +
          frame(5, { event: "message", message: { content: "Tests passed" } }) +
          "id: 6\ndata: [DONE]\n\n",
      ),
    );
    await running;
    assert.deepEqual(received.activities, [true, false]);
    assert.equal(received.started, 1);
    assert.deepEqual(received.tokens, ["Tests passed"]);
    assert.equal(received.done, 1);
    assert.deepEqual(received.errors, []);
  } finally {
    body.close();
    mock.restore();
  }
});

for (const multipart of [false, true]) {
  test(`${multipart ? "multipart" : "JSON"} stream reconnects without resending the request or duplicating events`, async () => {
    const received = recorder();
    const mock = installFetch((url) =>
      url.includes("/events?")
        ? sseResponse([
            frame(2, {
              event: "agent_activity",
              activity: "context_compaction",
              active: true,
            }),
            frame(3, {
              event: "agent_activity",
              activity: "context_compaction",
              active: false,
            }),
            frame(4, { event: "message", message: { content: "continued" } }),
            "id: 5\ndata: [DONE]\n\n",
          ])
        : sseResponse([
            frame(1, { event: "message", message: { content: "before" } }),
            frame(2, {
              event: "agent_activity",
              activity: "context_compaction",
              active: true,
            }),
          ]),
    );
    try {
      if (multipart)
        await streamChatWithFiles(
          [],
          "coder",
          received.callbacks,
          {},
          { conversationId: "qa", selectedSourceIds: ["source-a", "source-b"] },
        );
      else
        await streamChat([], "coder", received.callbacks, {
          conversationId: "qa",
          selectedSourceIds: ["source-a", "source-b"],
        });
      assert.deepEqual(received.tokens, ["before", "continued"]);
      assert.deepEqual(received.activities, [true, false]);
      assert.deepEqual(received.errors, []);
      assert.equal(received.done, 1);
      assert.equal(
        mock.calls.filter((call) => call.init?.method === "POST").length,
        1,
      );
      assert.equal(mock.calls[1].url, "/api/chat/stream/qa/events?after=2");
      const body = mock.calls[0].init?.body;
      const ids =
        body instanceof FormData
          ? body.getAll("selected_source_ids")
          : JSON.parse(String(body)).selected_source_ids;
      assert.deepEqual(ids, ["source-a", "source-b"]);
    } finally {
      mock.restore();
    }
  });
}

test("reload reconnect starts from the persisted checkpoint even if the first socket closes empty", async () => {
  const received = recorder();
  let connected = 0;
  const mock = installFetch((url) => {
    if (url.endsWith("/events")) {
      const response = sseResponse([]);
      response.headers.set("X-Stream-Cursor", "12");
      return response;
    }
    assert.equal(url, "/api/chat/stream/reload/events?after=12");
    return sseResponse([
      frame(13, { event: "message", message: { content: "tail" } }),
      "data: [DONE]\n\n",
    ]);
  });
  try {
    assert.equal(
      await resumeChatStream("reload", () => {
        connected++;
        return received.callbacks;
      }),
      true,
    );
    assert.equal(connected, 1);
    assert.deepEqual(received.tokens, ["tail"]);
    assert.equal(received.done, 1);
  } finally {
    mock.restore();
  }
});

test("unrecoverable disconnect reports an error rather than claiming completion", async () => {
  const received = recorder();
  const mock = installFetch(() => sseResponse([]));
  try {
    await streamChat([], "coder", received.callbacks, {
      conversationId: "dead",
    });
    assert.equal(mock.calls.length, 4);
    assert.equal(received.done, 0);
    assert.match(received.errors[0], /closed before completion/);
  } finally {
    mock.restore();
  }
});

test("user stop during reconnect cancels retries without a false error", async () => {
  const received = recorder();
  const mock = installFetch((url) =>
    url.endsWith("/stop")
      ? new Response("{}", { status: 404 })
      : sseResponse([]),
  );
  try {
    const running = streamChat([], "coder", received.callbacks, {
      conversationId: "stop",
    });
    await tick();
    await stopActiveStream("stop");
    await running;
    assert.equal(mock.calls.length, 2); // the message and the stop
    assert.deepEqual(received.errors, []);
    assert.equal(received.done, 1);
  } finally {
    mock.restore();
  }
});

test("stopping one chat leaves the answers of the others alone", async () => {
  const answering = recorder();
  const mock = installFetch((url) =>
    url.endsWith("/stop")
      ? new Response("{}", { status: 404 })
      : sseResponse([]),
  );
  try {
    const running = streamChat([], "coder", answering.callbacks, {
      conversationId: "busy",
    });
    await tick();
    assert.equal(hasActiveStream("busy"), true);
    await stopActiveStream("other");
    await stopActiveStream(null);
    await tick();
    assert.equal(answering.done, 0);
    await stopActiveStream("busy");
    await running;
    assert.equal(answering.done, 1);
    assert.equal(hasActiveStream("busy"), false);
  } finally {
    mock.restore();
  }
});

test("user stop ends an answer that was resumed after a reload", async () => {
  const received = recorder();
  const mock = installFetch((url) =>
    url.endsWith("/stop")
      ? new Response("{}", { status: 404 })
      : sseResponse([]),
  );
  try {
    const running = resumeChatStream("resumed", () => received.callbacks);
    await tick();
    await stopActiveStream("resumed");
    assert.equal(await running, true);
    assert.equal(received.done, 1);
  } finally {
    mock.restore();
  }
});

test("automatic reconnect never mixes a replacement execution into the original reply", async () => {
  const received = recorder();
  const mock = installFetch((url) => {
    const response = sseResponse(
      url.includes("/events?")
        ? [
            frame(1, {
              event: "message",
              message: { content: "another request" },
            }),
            "data: [DONE]\n\n",
          ]
        : [],
    );
    response.headers.set(
      "X-Stream-ID",
      url.includes("/events?") ? "replacement" : "original",
    );
    return response;
  });
  try {
    await streamChat([], "coder", received.callbacks, { conversationId: "qa" });
    assert.deepEqual(received.tokens, []);
    assert.equal(received.done, 0);
    assert.match(received.errors[0], /refusing to mix responses/);
  } finally {
    mock.restore();
  }
});

test("partial frame at disconnect is replayed from the last completely dispatched event", async () => {
  const received = recorder();
  const mock = installFetch((url) => {
    if (url.includes("/events?")) {
      assert.equal(url, "/api/chat/stream/qa/events?after=1");
      return sseResponse([
        frame(2, { event: "message", message: { content: "second" } }),
        "data: [DONE]\n\n",
      ]);
    }
    return sseResponse([
      frame(1, { event: "message", message: { content: "first" } }),
      'id: 2\ndata: {"event":"message","message":',
    ]);
  });
  try {
    await streamChat([], "coder", received.callbacks, { conversationId: "qa" });
    assert.deepEqual(received.tokens, ["first", "second"]);
    assert.equal(received.done, 1);
  } finally {
    mock.restore();
  }
});

for (const outage of ["network", "gateway"]) {
  test(`an answer continues after a longer ${outage} outage and gives up in the end`, async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    let failing = 7;
    const mock = installFetch((url) => {
      if (!url.includes("/events?"))
        return sseResponse([
          frame(1, { event: "message", message: { content: "first" } }),
        ]);
      if (failing-- > 0) {
        if (outage === "network") throw new TypeError("Failed to fetch");
        return new Response("", { status: 502 });
      }
      return sseResponse([
        frame(2, { event: "message", message: { content: "second" } }),
        "data: [DONE]\n\n",
      ]);
    });
    const run = async () => {
      const received = recorder();
      let running = true;
      const stream = streamChat([], "coder", received.callbacks, {
        conversationId: "qa",
      }).finally(() => (running = false));
      let seconds = 0;
      for (; running && seconds < 60; seconds++) {
        await tick();
        await tick();
        t.mock.timers.tick(1000);
      }
      assert.equal(running, false);
      await stream;
      return { received, seconds };
    };
    try {
      const { received } = await run();
      assert.deepEqual(received.tokens, ["first", "second"]);
      assert.deepEqual(received.errors, []);
      assert.equal(received.done, 1);

      failing = Infinity;
      const lost = await run();
      assert.equal(lost.received.done, 0);
      assert.equal(lost.received.errors.length, 1);
      assert.ok(lost.seconds > 15 && lost.seconds < 40, `${lost.seconds}`);
    } finally {
      mock.restore();
    }
  });
}

test("large messages are not sent in the way browsers limit to 64 KiB", async () => {
  const large = "é".repeat(40_000);
  const sent: (boolean | undefined)[] = [];
  const mock = installFetch((_url, init) => {
    sent.push(init?.keepalive);
    return sseResponse(["data: [DONE]\n\n"]);
  });
  const { callbacks } = recorder();
  const ask = (content: string) => [{ role: "user", content }];
  const options = { conversationId: "size" };
  try {
    await streamChat(ask("hi"), "m", callbacks, options);
    await streamChat(ask(large), "m", callbacks, options);
    for (const file of ["hi", large])
      await streamChatWithFiles(
        ask("read this"),
        "m",
        callbacks,
        { documents: [new File([file], "a.txt")] },
        options,
      );
    assert.deepEqual(sent, [true, false, true, false]);
  } finally {
    mock.restore();
  }
});

test("a refused message says why", async () => {
  const reason = "Wait for the current response to finish";
  const replies = [
    Response.json({ detail: reason }, { status: 409 }),
    Response.json({ detail: "Too many temporary chats" }, { status: 429 }),
    Response.json({ detail: [{ msg: "field" }] }, { status: 422 }),
    new Response("Bad Gateway", { status: 502 }),
  ];
  const mock = installFetch(() => replies.shift()!);
  const { callbacks, errors } = recorder();
  try {
    await streamChat([], "m", callbacks);
    await streamChatWithFiles([], "m", callbacks, {});
    await streamChat([], "m", callbacks);
    await streamChat([], "m", callbacks);
    assert.deepEqual(errors, [
      reason,
      "Too many temporary chats",
      "HTTP 422",
      "HTTP 502",
    ]);
  } finally {
    mock.restore();
  }
});

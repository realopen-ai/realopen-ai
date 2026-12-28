/**
 * Tests for src/store/chatStore.ts — the core conversation store.
 *
 * Direct import requires the alias hooks (`@/api/client`,
 * `@/store/toolCallPersistence`, … — see tests/helpers/viteCompat.ts); all
 * REST traffic is served by the globalThis.fetch mock. Two layers are
 * covered: the pure dtoToMessage() conversion (backend JSONB → frontend
 * Message/blocks/deliverables) and the store actions (conversation CRUD
 * with optimistic updates, block-based streaming assembly, digest progress
 * and deliverable bookkeeping).
 */
import assert from "node:assert/strict";
import test from "node:test";

import "./helpers/viteCompat.ts";
import { installFetch, jsonResponse } from "./helpers/fetchMock.ts";

const { dtoToMessage, useChatStore } =
  await import("../src/store/chatStore.ts");
import type { MessageDTO } from "../src/api/client.ts";
import { isChatStreaming } from "../src/lib/conversationActivity.ts";

// ── Fixtures ────────────────────────────────────────────────────────────

function messageDTO(overrides: Partial<MessageDTO> = {}): MessageDTO {
  return {
    id: "m1",
    conversationId: "c1",
    role: "assistant",
    content: "hello",
    model: "qwen3:4b",
    tokens: null,
    hasImage: false,
    hasDocument: false,
    imageCount: 0,
    documentCount: 0,
    createdAt: 1_700_000_000_000,
    ...overrides,
  };
}

function conversation(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id,
    title: `Conversation ${id}`,
    messages: [],
    model: "qwen3:4b",
    createdAt: 1,
    updatedAt: 1,
    pinned: false,
    archived: false,
    pinnedAt: null,
    archivedAt: null,
    ...overrides,
  };
}

function reset(overrides: Record<string, unknown> = {}) {
  useChatStore.setState({
    conversations: [],
    activeConversationId: null,
    models: [],
    selectedModel: "default",
    profileName: "",
    profileLabel: "",
    isStreaming: false,
    isChangingBranch: false,
    isLoadingConversations: false,
    modules: [],
    isLoadingModules: false,
    ...overrides,
  });
}

function activeMessages() {
  return useChatStore.getState().getActiveMessages();
}

// ── dtoToMessage: pure backend → frontend conversion ───────────────────

test("dtoToMessage restores the command source IDs and filenames", () => {
  const titles = { "source-a": "Case Study.pptx", "source-b": "Notes.pdf" };
  const message = dtoToMessage(
    messageDTO({
      role: "user",
      selectedSourceIds: ["source-a", "source-b"],
      selectedSourceTitles: titles,
    }),
  );
  assert.deepEqual(message.selectedSourceIds, ["source-a", "source-b"]);
  assert.deepEqual(message.selectedSourceTitles, titles);
});

test("dtoToMessage maps plain thinking/text blocks with stable ids", () => {
  const message = dtoToMessage(
    messageDTO({
      blocks: [
        { type: "thinking", content: "hmm", duration: 2 },
        { type: "text", content: "answer" },
        { type: "error", content: "boom" },
      ],
    }),
  );

  assert.deepEqual(
    message.blocks?.map((b) => [b.id, b.type, b.content]),
    [
      ["block-m1-0", "thinking", "hmm"],
      ["block-m1-1", "text", "answer"],
      ["block-m1-2", "error", "boom"],
    ],
  );
  assert.equal(message.blocks?.[0].duration, 2);
});

test("dtoToMessage fills tool_call defaults for legacy JSONB rows", () => {
  const message = dtoToMessage(
    messageDTO({
      blocks: [{ type: "tool_call", tool_call: {} }],
    }),
  );
  const toolCall = message.blocks?.[0].toolCall!;

  // Everything missing falls back instead of crashing the renderer.
  assert.equal(toolCall.id, "tc-m1-0");
  assert.equal(toolCall.type, "websearch");
  assert.equal(toolCall.status, "completed");
  assert.equal(toolCall.title, "Tool"); // falls back to the raw type
  assert.equal(toolCall.startedAt, 1_700_000_000_000); // dto.createdAt
  assert.equal(toolCall.completedAt, undefined);
});

test("dtoToMessage normalizes legacy second timestamps and keeps details", () => {
  const message = dtoToMessage(
    messageDTO({
      createdAt: 1_700_000_000, // seconds
      blocks: [
        {
          type: "tool_call",
          tool_call: {
            id: "tc-9",
            type: "code_exec",
            status: "error",
            title: "Run code",
            startedAt: 1_700_000_000, // legacy seconds → ms
            completedAt: 1_700_000_002,
            durationMs: 2000,
            language: "python",
            code: "print('hi')",
            output: "hi",
            exitCode: 0,
            // nested coder details must survive the round-trip
            filePath: "/app/main.py",
            fileContent: "print('hi')",
            diff: "+print('hi')",
            previewUrl: "/api/sandboxes/s1/preview/8000/",
            previewPort: 8000,
            sandboxId: "s1",
            sandbox: { id: "s1", name: "w", status: "running" },
            unrelated: "dropped",
          },
        },
      ],
    }),
  );
  const toolCall = message.blocks?.[0].toolCall!;

  assert.equal(toolCall.startedAt, 1_700_000_000_000);
  assert.equal(toolCall.completedAt, 1_700_000_002_000);
  assert.equal(toolCall.exitCode, 0);
  assert.equal(toolCall.filePath, "/app/main.py");
  assert.equal(toolCall.previewPort, 8000);
  assert.deepEqual(toolCall.sandbox, {
    id: "s1",
    name: "w",
    status: "running",
  });
  assert.equal("unrelated" in toolCall, false);
});

test("dtoToMessage derives streaming state and completion defaults", () => {
  const streaming = dtoToMessage(messageDTO({ completionStatus: "streaming" }));
  assert.equal(streaming.isStreaming, true);
  assert.equal(streaming.completionStatus, "streaming");

  const legacy = dtoToMessage(messageDTO({ role: "user", blocks: null }));
  assert.equal(legacy.isStreaming, false);
  assert.equal(legacy.completionStatus, "completed");
  assert.equal(legacy.blocks, undefined);
});

test("dtoToMessage backfills pptx report thumbnails", () => {
  const message = dtoToMessage(
    messageDTO({
      deliverables: [
        {
          type: "report",
          format: "pdf",
          filename: "a.pdf",
          file_path: "/a",
          download_url: "/api/reports/1/file",
        },
        {
          type: "report",
          format: "pptx",
          filename: "b.pptx",
          file_path: "/b",
          download_url: "/api/reports/2/file",
          report_id: "r2",
        },
        {
          type: "report",
          format: "pptx",
          filename: "c.pptx",
          file_path: "/c",
          download_url: "/api/reports/3/file",
          report_id: "r3",
          thumbnail_url: "/custom.png",
        },
      ],
    }),
  );

  const [pdf, pptx, custom] = message.deliverables!;
  assert.equal(pdf.thumbnail_url, undefined); // only pptx gets the fallback
  assert.equal(pptx.thumbnail_url, "/api/reports/r2/thumbnail");
  assert.equal(custom.thumbnail_url, "/custom.png"); // explicit wins
});

// ── Conversation list / CRUD ────────────────────────────────────────────

test("loadConversations() fetches active + archived lists and preserves loaded messages", async () => {
  reset({
    conversations: [
      conversation("keep", {
        messages: [dtoToMessage(messageDTO({ id: "kept" }))],
      }),
    ],
  });
  const urls: string[] = [];
  const mock = installFetch((url) => {
    urls.push(url);
    if (url === "/api/conversations?limit=50&offset=0&archived=false") {
      return jsonResponse({
        conversations: [
          {
            id: "keep",
            title: "Keep",
            model: null,
            createdAt: 5,
            updatedAt: 5,
          },
          {
            id: "fresh",
            title: null,
            model: null,
            createdAt: 6,
            updatedAt: 6,
            pinned: true,
          },
        ],
      });
    }
    if (url === "/api/conversations?limit=100&offset=0&archived=true") {
      return jsonResponse({
        conversations: [
          {
            id: "arch",
            title: "Archived",
            model: null,
            createdAt: 4,
            updatedAt: 4,
            archived: true,
          },
        ],
      });
    }
    throw new Error(`Unexpected fetch in test: ${url}`);
  });
  try {
    await useChatStore.getState().loadConversations();

    const state = useChatStore.getState();
    assert.equal(state.isLoadingConversations, false);
    assert.deepEqual(
      state.conversations.map((c) => c.id),
      ["keep", "fresh", "arch"],
    );
    // Defaults applied for missing backend fields.
    assert.equal(state.conversations[1].title, "New Chat");
    assert.equal(state.conversations[1].model, "default");
    assert.equal(state.conversations[1].pinned, true);
    // Already-loaded messages survive the refresh.
    assert.equal(state.conversations[0].messages.length, 1);
    assert.equal(state.conversations[0].messages[0].id, "kept");
    // Fresh conversations start with lazy (empty) messages.
    assert.equal(state.conversations[1].messages.length, 0);
  } finally {
    mock.restore();
  }
});

test("older conversations are loaded on request and a failure keeps the list", async () => {
  reset({ conversations: [] });
  useChatStore.setState({
    conversationLimits: { active: 50, archived: 100 },
    hasMoreConversations: { active: false, archived: false },
  });
  const chats = Array.from({ length: 70 }, (_, i) => ({
    id: `c${i}`,
    title: `Chat ${i}`,
    model: null,
    createdAt: i,
    updatedAt: i,
  }));
  let works = true;
  const mock = installFetch((url) => {
    if (!works) return jsonResponse({}, 500);
    const query = new URL(url, "http://localhost").searchParams;
    return jsonResponse({
      conversations:
        query.get("archived") === "true"
          ? []
          : chats.slice(0, Number(query.get("limit"))),
    });
  });
  try {
    const store = useChatStore.getState();
    await store.loadConversations();
    assert.equal(useChatStore.getState().conversations.length, 50);
    assert.equal(useChatStore.getState().hasMoreConversations.active, true);

    await store.loadMoreConversations("active");
    assert.equal(useChatStore.getState().conversations.length, 70);
    assert.equal(useChatStore.getState().hasMoreConversations.active, false);

    // A refresh keeps the older ones, and so does one that fails.
    await store.loadConversations();
    assert.equal(useChatStore.getState().conversations.length, 70);
    works = false;
    await store.loadConversations();
    assert.equal(useChatStore.getState().conversations.length, 70);
    assert.equal(useChatStore.getState().isLoadingConversations, false);
  } finally {
    mock.restore();
  }
});

test("createConversation() prefers the backend and falls back to a local id", async () => {
  reset({ selectedModel: "qwen3:4b" });
  let backendWorks = true;
  const mock = installFetch((url, init) => {
    assert.equal(url, "/api/conversations?title=New+Chat&model=qwen3%3A4b");
    assert.equal(init?.method, "POST");
    if (!backendWorks) return jsonResponse({}, 500);
    return jsonResponse({
      id: "from-backend",
      title: "New Chat",
      model: "qwen3:4b",
      createdAt: 1,
      updatedAt: 1,
    });
  });
  try {
    const backendId = await useChatStore.getState().createConversation();
    assert.equal(backendId, "from-backend");
    assert.equal(useChatStore.getState().activeConversationId, "from-backend");

    backendWorks = false;
    const localId = await useChatStore.getState().createConversation();
    assert.match(localId, /^local-/);
    assert.equal(useChatStore.getState().activeConversationId, localId);
    assert.equal(useChatStore.getState().conversations.length, 2);
    assert.equal(useChatStore.getState().conversations[0].id, localId);
  } finally {
    mock.restore();
  }
});

test("a deleted chat takes its unsent message with it, unless deleting fails", async () => {
  const { chatDrafts } = await import("../src/lib/chatDrafts.ts");
  let works = false;
  const mock = installFetch(() => jsonResponse({}, works ? 200 : 500));
  try {
    reset({ conversations: [conversation("a"), conversation("b")] });
    chatDrafts.set("a", { input: "unsent", attachments: [] });
    chatDrafts.set("b", { input: "other", attachments: [] });
    await useChatStore.getState().deleteConversation("a");
    assert.equal(chatDrafts.get("a")?.input, "unsent");
    works = true;
    await useChatStore.getState().deleteConversation("a");
    assert.equal(chatDrafts.get("a"), undefined);
    assert.equal(chatDrafts.get("b")?.input, "other");
  } finally {
    chatDrafts.delete("b");
    mock.restore();
  }
});

test("deleteConversation() removes optimistically and clears the active id", async () => {
  reset({
    conversations: [conversation("a"), conversation("b")],
    activeConversationId: "a",
  });
  const urls: string[] = [];
  const mock = installFetch((url, init) => {
    urls.push(`${init?.method} ${url}`);
    return jsonResponse({}, 200);
  });
  try {
    await useChatStore.getState().deleteConversation("a");
    assert.deepEqual(
      useChatStore.getState().conversations.map((c) => c.id),
      ["b"],
    );
    assert.equal(useChatStore.getState().activeConversationId, null);
    assert.deepEqual(urls, ["DELETE /api/conversations/a"]);

    // Deleting a non-active conversation leaves the active id alone.
    useChatStore.setState({ activeConversationId: "b" });
    await useChatStore.getState().deleteConversation("ghost");
    assert.equal(useChatStore.getState().activeConversationId, "b");
  } finally {
    mock.restore();
  }
});

test("deleteConversation() shows a conversation again when it could not be deleted", async () => {
  reset({ conversations: [conversation("a"), conversation("b")] });
  let status = 500;
  const mock = installFetch(() => jsonResponse({}, status));
  const ids = () =>
    useChatStore
      .getState()
      .conversations.map((c) => c.id)
      .sort();
  try {
    await useChatStore.getState().deleteConversation("a");
    assert.deepEqual(ids(), ["a", "b"]);

    // Already gone on the server: nothing to show again.
    status = 404;
    await useChatStore.getState().deleteConversation("a");
    assert.deepEqual(ids(), ["b"]);
  } finally {
    mock.restore();
  }
});

test("loadMessages() keeps the messages on screen when it fails", async () => {
  reset({
    conversations: [
      conversation("a", {
        messages: [dtoToMessage(messageDTO({ id: "kept" }))],
      }),
    ],
  });
  const mock = installFetch(() => jsonResponse({}, 500));
  try {
    assert.equal(await useChatStore.getState().loadMessages("a"), false);
    assert.equal(
      useChatStore.getState().conversations[0].messages[0].id,
      "kept",
    );
  } finally {
    mock.restore();
  }
});

test("saveLocalConversation() gives an unsaved chat its real id", async () => {
  reset({
    conversations: [conversation("local-1")],
    activeConversationId: "local-1",
  });
  let works = false;
  const mock = installFetch(() =>
    works
      ? jsonResponse({
          id: "real",
          title: "New Chat",
          createdAt: 1,
          updatedAt: 1,
        })
      : jsonResponse({}, 500),
  );
  try {
    const store = useChatStore.getState();
    assert.equal(await store.saveLocalConversation("local-1"), "local-1");
    works = true;
    assert.equal(await store.saveLocalConversation("local-1"), "real");
    assert.equal(useChatStore.getState().conversations[0].id, "real");
    assert.equal(useChatStore.getState().activeConversationId, "real");
  } finally {
    mock.restore();
  }
});

test("setActiveConversation() lazily loads messages once", async () => {
  reset({ conversations: [conversation("c1")] });
  let fetches = 0;
  const mock = installFetch((url) => {
    fetches += 1;
    assert.equal(url, "/api/conversations/c1");
    return jsonResponse({
      messages: [
        messageDTO({ id: "m1" }),
        messageDTO({ id: "m2", role: "user" }),
      ],
    });
  });
  try {
    useChatStore.getState().setActiveConversation("c1");
    // The load is kicked off but awaited internally; flush the microtasks.
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.equal(fetches, 1);
    assert.deepEqual(
      activeMessages().map((m) => m.id),
      ["m1", "m2"],
    );

    // Re-selecting does not reload — messages are already in the store.
    useChatStore.getState().setActiveConversation("c1");
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.equal(fetches, 1);
  } finally {
    mock.restore();
  }
});

test("loadConversationById() rejects when the server fails or the user left", async () => {
  reset({ conversations: [] });
  let status = 503;
  const mock = installFetch(() => jsonResponse({}, status));
  const load = useChatStore.getState().loadConversationById;
  try {
    await assert.rejects(load("a"), /HTTP 503/);
    status = 400;
    assert.equal(await load("not-an-id"), false);
    status = 404;
    const left = new AbortController();
    left.abort();
    await assert.rejects(load("a", left.signal));
    assert.equal(useChatStore.getState().conversations.length, 0);
  } finally {
    mock.restore();
  }
});

test("loadConversationById() reports 404 and adopts found conversations", async () => {
  reset({
    conversations: [
      conversation("loaded", { messages: [dtoToMessage(messageDTO())] }),
    ],
  });
  const mock = installFetch((url) => {
    if (url === "/api/conversations/missing")
      return jsonResponse({ detail: "not found" }, 404);
    if (url === "/api/conversations/new") {
      return jsonResponse({
        conversation: {
          id: "new",
          title: "New",
          model: null,
          createdAt: 1,
          updatedAt: 1,
        },
        messages: [messageDTO({ id: "fresh-1" })],
      });
    }
    if (url === "/api/conversations/loaded") {
      return jsonResponse({
        conversation: {
          id: "loaded",
          title: "Loaded",
          model: null,
          createdAt: 1,
          updatedAt: 1,
        },
        messages: [messageDTO({ id: "server-1" })],
      });
    }
    throw new Error(`Unexpected fetch in test: ${url}`);
  });
  try {
    assert.equal(
      await useChatStore.getState().loadConversationById("missing"),
      false,
    );
    assert.equal(useChatStore.getState().conversations.length, 1);

    assert.equal(
      await useChatStore.getState().loadConversationById("new"),
      true,
    );
    assert.equal(useChatStore.getState().activeConversationId, "new");
    assert.deepEqual(
      useChatStore.getState().conversations.map((c) => c.id),
      ["new", "loaded"],
    );
    assert.equal(useChatStore.getState().conversations[0].messages.length, 1);

    // Direct URL access to an already-loaded conversation keeps its
    // messages (they may be mid-stream).
    assert.equal(
      await useChatStore.getState().loadConversationById("loaded"),
      true,
    );
    const loaded = useChatStore
      .getState()
      .conversations.find((c) => c.id === "loaded")!;
    assert.equal(loaded.messages[0].id, "m1");
  } finally {
    mock.restore();
  }
});

// ── Message + title/flag mutations ──────────────────────────────────────

test("addMessage() defaults blocks for assistant messages only", () => {
  reset({ conversations: [conversation("c1")], activeConversationId: "c1" });

  const userMsgId = useChatStore.getState().addMessage("c1", {
    role: "user",
    content: "hi",
  });
  const assistantMsgId = useChatStore.getState().addMessage("c1", {
    role: "assistant",
    content: "",
  });

  const messages = activeMessages();
  assert.equal(messages.length, 2);
  assert.match(userMsgId, /^msg-/);
  assert.match(assistantMsgId, /^msg-/);
  assert.equal(messages[0].blocks, undefined);
  assert.deepEqual(messages[1].blocks, []);
  assert.equal(messages[1].isStreaming, false);
  assert.ok(messages[1].createdAt > 0);
});

test("updateMessage() patches only the targeted message", () => {
  reset({ conversations: [conversation("c1")], activeConversationId: "c1" });
  const id = useChatStore.getState().addMessage("c1", {
    role: "assistant",
    content: "",
  });
  useChatStore.getState().addMessage("c1", { role: "user", content: "other" });

  useChatStore.getState().updateMessage("c1", id, {
    content: "done",
    completionStatus: "completed",
  });

  assert.equal(activeMessages()[0].content, "done");
  assert.equal(activeMessages()[0].completionStatus, "completed");
  assert.equal(activeMessages()[1].content, "other");
});

test("setConversationTitle() trims and ignores empty titles", () => {
  reset({ conversations: [conversation("c1", { title: "Before" })] });

  useChatStore.getState().setConversationTitle("c1", "  After  ");
  assert.equal(useChatStore.getState().conversations[0].title, "After");

  useChatStore.getState().setConversationTitle("c1", "   ");
  assert.equal(useChatStore.getState().conversations[0].title, "After");
});

test("renameConversation() updates optimistically and reverts on failure", async () => {
  reset({ conversations: [conversation("c1", { title: "Before" })] });
  let ok = true;
  const mock = installFetch((url, init) => {
    assert.equal(init?.method, "PATCH");
    assert.equal(url, "/api/conversations/c1?title=After");
    return jsonResponse({}, ok ? 200 : 500);
  });
  try {
    // Same title → no request at all.
    await useChatStore.getState().renameConversation("c1", "Before");
    assert.equal(mock.calls.length, 0);

    await useChatStore.getState().renameConversation("c1", "After");
    assert.equal(useChatStore.getState().conversations[0].title, "After");

    // A failed rename reverts to the title the user still sees.
    ok = false;
    await useChatStore.getState().renameConversation("c1", "Final");
    assert.equal(useChatStore.getState().conversations[0].title, "After");
  } finally {
    mock.restore();
  }
});

test("togglePinConversation() pins-and-unarchives, reverts on failure", async () => {
  reset({
    conversations: [conversation("c1", { archived: true, archivedAt: 9 })],
  });
  let ok = true;
  const mock = installFetch((url, init) => {
    assert.equal(url, "/api/conversations/c1?pinned=true");
    assert.equal(init?.method, "PATCH");
    return jsonResponse({}, ok ? 200 : 500);
  });
  try {
    await useChatStore.getState().togglePinConversation("c1");
    let conv = useChatStore.getState().conversations[0];
    assert.equal(conv.pinned, true);
    assert.ok(conv.pinnedAt !== null);
    assert.equal(conv.archived, false); // pin implies unarchive
    assert.equal(conv.archivedAt, null);

    // Failed unpin reverts to the previous flags.
    ok = false;
    await useChatStore.getState().togglePinConversation("c1");
    conv = useChatStore.getState().conversations[0];
    assert.equal(conv.pinned, true);
    assert.equal(conv.archived, false);
  } finally {
    mock.restore();
  }
});

test("toggleArchiveConversation() archives-and-unpins, reverts on failure", async () => {
  reset({
    conversations: [conversation("c1", { pinned: true, pinnedAt: 9 })],
  });
  let ok = true;
  const mock = installFetch((url, init) => {
    assert.equal(url, "/api/conversations/c1?archived=true");
    assert.equal(init?.method, "PATCH");
    return jsonResponse({}, ok ? 200 : 500);
  });
  try {
    await useChatStore.getState().toggleArchiveConversation("c1");
    let conv = useChatStore.getState().conversations[0];
    assert.equal(conv.archived, true);
    assert.ok(conv.archivedAt !== null);
    assert.equal(conv.pinned, false); // archive implies unpin
    assert.equal(conv.pinnedAt, null);

    ok = false;
    await useChatStore.getState().toggleArchiveConversation("c1");
    conv = useChatStore.getState().conversations[0];
    assert.equal(conv.archived, true);
    assert.equal(conv.pinned, false);
  } finally {
    mock.restore();
  }
});

// ── Block-based streaming assembly ──────────────────────────────────────

function seededAssistant() {
  reset({ conversations: [conversation("c1")], activeConversationId: "c1" });
  const messageId = useChatStore.getState().addMessage("c1", {
    role: "assistant",
    content: "",
    isStreaming: false,
    completionStatus: "streaming",
  } as never);
  return messageId;
}

test("thinking blocks accumulate tokens and finalize with a duration", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();

  store.startThinkingBlock("c1", messageId);
  store.appendThinkingToken("c1", messageId, "let me ");
  store.appendThinkingToken("c1", messageId, "think");
  store.finishThinkingBlock("c1", messageId, 3);

  const blocks = activeMessages()[0].blocks!;
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, "thinking");
  assert.equal(blocks[0].id, `block-${messageId}-0`);
  assert.equal(blocks[0].content, "let me think");
  assert.equal(blocks[0].duration, 3);
});

test("thinking tokens are ignored once another block type is appended", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();

  store.startThinkingBlock("c1", messageId);
  store.appendTextToken("c1", messageId, "answer");
  // A late thinking token after the text block must not corrupt the text.
  store.appendThinkingToken("c1", messageId, "stray");
  store.finishThinkingBlock("c1", messageId, 1);

  const blocks = activeMessages()[0].blocks!;
  assert.deepEqual(
    blocks.map((b) => [b.type, b.content]),
    [
      ["thinking", ""],
      ["text", "answer"],
    ],
  );
  // finishThinkingBlock on a non-thinking tail is a no-op too.
  assert.equal(blocks[blocks.length - 1].duration, undefined);
});

test("text tokens merge into the trailing text block and mirror into content", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();

  store.startThinkingBlock("c1", messageId);
  store.appendTextToken("c1", messageId, "Hello ");
  store.appendTextToken("c1", messageId, "world");
  store.startToolCallBlock("c1", messageId, {
    id: "tc-1",
    type: "websearch",
    status: "running",
    title: "Search",
    startedAt: 1,
  });
  // Text after a tool call opens a NEW text block (chronological flow).
  store.appendTextToken("c1", messageId, "After");

  const message = activeMessages()[0];
  assert.deepEqual(
    message.blocks?.map((b) => b.type),
    ["thinking", "text", "tool_call", "text"],
  );
  assert.equal(message.blocks?.[1].content, "Hello world");
  assert.equal(message.blocks?.[3].content, "After");
  // content mirrors all text tokens for plain-text consumers.
  assert.equal(message.content, "Hello worldAfter");
});

test("tool call blocks update by tool call id and accept RAG sources", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();

  store.startToolCallBlock("c1", messageId, {
    id: "tc-1",
    type: "rag_search",
    status: "running",
    title: "Search knowledge",
    startedAt: 1,
  });
  store.startToolCallBlock("c1", messageId, {
    id: "tc-2",
    type: "code_exec",
    status: "running",
    title: "Run code",
    startedAt: 2,
  });

  store.updateToolCallBlock("c1", messageId, "tc-1", {
    status: "completed",
    completedAt: 5,
    durationMs: 4,
  });
  store.setToolCallSources("c1", messageId, "tc-1", [
    {
      document_id: "d1",
      document_filename: "doc.pdf",
      chunk_id: "ch1",
      text: "text",
      snippet: "snip",
      page_number: 1,
      line_start: null,
      line_end: null,
      chunk_type: "text",
      score: 0.9,
      vector_sim: 0.8,
      bm25_score: 1.2,
    },
  ]);

  const blocks = activeMessages()[0].blocks!;
  const first = blocks.find((b) => b.toolCall?.id === "tc-1")!.toolCall!;
  const second = blocks.find((b) => b.toolCall?.id === "tc-2")!.toolCall!;
  assert.equal(first.status, "completed");
  assert.equal(first.durationMs, 4);
  assert.equal(first.sources?.length, 1);
  assert.equal(second.status, "running"); // untouched
  assert.equal(second.sources, undefined);
});

test("setGenerationDuration() accumulates across agent rounds", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();

  store.setGenerationDuration("c1", messageId, 2);
  store.setGenerationDuration("c1", messageId, 3);

  assert.equal(activeMessages()[0].generationDuration, 5);
});

test("setStreaming(false) stamps completedAt and leaves the other chats alone", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();
  const other = conversation("c2", { messages: [] });
  useChatStore.setState((s) => ({
    conversations: [...s.conversations, other],
  }));
  const otherId = store.addMessage("c2", { role: "assistant", content: "" });
  store.setStreaming("c1", messageId, true);
  store.setStreaming("c2", otherId, true);
  store.setStreaming("c1", messageId, false);

  const message = activeMessages()[0];
  assert.equal(message.isStreaming, false);
  assert.ok(message.completedAt !== undefined);
  const { conversations } = useChatStore.getState();
  assert.equal(isChatStreaming(conversations, "c1"), false);
  assert.equal(isChatStreaming(conversations, "c2"), true);
  assert.equal(isChatStreaming(conversations, null), false);
});

test("a lost answer is ended, so that the chat can be used again", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();
  store.appendTextToken("c1", messageId, "partial");
  store.setStreaming("c1", messageId, true);
  store.failStreamingMessages("c1", "lost");
  const message = activeMessages()[0];
  assert.equal(message.isStreaming, false);
  assert.equal(message.completionStatus, "error");
  assert.deepEqual(
    message.blocks?.map((b) => b.content),
    ["partial", "lost"],
  );
  store.failStreamingMessages("c1", "again");
  assert.equal(activeMessages()[0].blocks?.length, 2);
});

test("addDigestProgress() dedupes identical re-delivered events", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();
  const item = (filename: string, stage: string, percent: number) => ({
    filename,
    stage,
    percent,
    details: stage,
  });

  // The dedupe key is filename+stage+percent — an SSE event replayed
  // verbatim replaces its earlier copy instead of stacking up.
  store.addDigestProgress(
    "c1",
    messageId,
    item("a.pdf", "extracting_text", 10),
  );
  store.addDigestProgress(
    "c1",
    messageId,
    item("a.pdf", "extracting_text", 10),
  );
  // A changed percent is a NEW progress step, not a replacement.
  store.addDigestProgress(
    "c1",
    messageId,
    item("a.pdf", "extracting_text", 20),
  );
  store.addDigestProgress("c1", messageId, item("b.pdf", "chunking", 50));

  const progress = activeMessages()[0].digestProgress!;
  assert.deepEqual(
    progress.map((p) => [p.filename, p.stage, p.percent]),
    [
      ["a.pdf", "extracting_text", 10],
      ["a.pdf", "extracting_text", 20],
      ["b.pdf", "chunking", 50],
    ],
  );
});

test("addDeliverables() dedupes by download_url and backfills pptx thumbnails", () => {
  const messageId = seededAssistant();
  const store = useChatStore.getState();
  const report = {
    type: "report",
    format: "docx",
    filename: "r.docx",
    file_path: "/r",
    download_url: "/api/reports/1/file",
  };

  store.addDeliverables("c1", messageId, [report]);
  store.addDeliverables("c1", messageId, [
    report, // duplicate download_url → ignored
    {
      type: "report",
      format: "pptx",
      filename: "r.pptx",
      file_path: "/r2",
      download_url: "/api/reports/2/file",
      report_id: "r2",
    },
  ]);

  const deliverables = activeMessages()[0].deliverables!;
  assert.equal(deliverables.length, 2);
  assert.equal(deliverables[0].format, "docx");
  assert.equal(deliverables[1].thumbnail_url, "/api/reports/r2/thumbnail");
});

// ── Modules ─────────────────────────────────────────────────────────────

test("loadModules() replaces the module list", async () => {
  reset();
  const mock = installFetch((url) => {
    assert.equal(url, "/api/modules");
    return jsonResponse({
      modules: [
        {
          name: "assistant",
          required: true,
          enabled: true,
          label: "Assistant",
          description: "",
          icon: "sparkles",
          available: true,
          models_downloaded: true,
          can_toggle: false,
          requirements_met: true,
        },
      ],
    });
  });
  try {
    await useChatStore.getState().loadModules();
    assert.equal(useChatStore.getState().modules.length, 1);
    assert.equal(useChatStore.getState().isLoadingModules, false);
  } finally {
    mock.restore();
  }
});

test("toggleModule() updates the row, reloads models, and reports failure", async () => {
  reset({
    modules: [
      {
        name: "vision",
        required: false,
        enabled: false,
        label: "Vision",
        description: "",
        icon: "eye",
        available: true,
        models_downloaded: false,
        can_toggle: true,
        requirements_met: true,
      },
    ],
  });
  let ok = true;
  const urls: string[] = [];
  const mock = installFetch((url, init) => {
    urls.push(url);
    if (url === "/api/modules/toggle") {
      assert.equal(init?.method, "POST");
      assert.deepEqual(JSON.parse(String(init?.body)), {
        module: "vision",
        enabled: true,
      });
      return ok
        ? jsonResponse({
            module: "vision",
            enabled: true,
            models_downloaded: true,
          })
        : jsonResponse({}, 500);
    }
    if (url === "/api/profile/models") {
      return jsonResponse({
        profile: "cpu_small",
        label: "CPU",
        models: [
          {
            id: "moondream:1.8b",
            type: "vision",
            role: "default_vision",
            description: "",
            size: "1.7 GB",
          },
        ],
      });
    }
    throw new Error(`Unexpected fetch in test: ${url}`);
  });
  try {
    assert.equal(
      await useChatStore.getState().toggleModule("vision", true),
      true,
    );
    assert.equal(useChatStore.getState().modules[0].enabled, true);
    assert.equal(useChatStore.getState().modules[0].models_downloaded, true);
    // The model dropdown was refreshed to include the new module's models.
    assert.deepEqual(
      useChatStore.getState().models.map((m) => m.id),
      ["moondream:1.8b"],
    );

    ok = false;
    assert.equal(
      await useChatStore.getState().toggleModule("vision", false),
      false,
    );
    assert.deepEqual(urls, [
      "/api/modules/toggle",
      "/api/profile/models",
      "/api/modules/toggle",
    ]);
  } finally {
    mock.restore();
  }
});

test("getActiveConversation() follows the active id", () => {
  reset({
    conversations: [conversation("a"), conversation("b")],
    activeConversationId: "b",
  });
  assert.equal(useChatStore.getState().getActiveConversation()?.id, "b");

  useChatStore.setState({ activeConversationId: "ghost" });
  assert.equal(useChatStore.getState().getActiveConversation(), undefined);
  assert.deepEqual(useChatStore.getState().getActiveMessages(), []);
});

test("reload merges historical image progress into the completed call and keeps images", () => {
  const result = [
    {
      type: "image",
      data: "saved-png",
      original_data: "original-png",
      filename: "image.png",
    },
  ];
  const dto = messageDTO({
    blocks: [
      { type: "thinking", content: "Planning" },
      ...Array.from({ length: 9 }, (_, completed) => ({
        type: "tool_call",
        tool_call: {
          id: "image-1",
          type: "image_gen",
          status: "running",
          startedAt: 1700000000000,
          progress: { stage: "Upscaling image", completed, total: 9 },
        },
      })),
      {
        type: "tool_call",
        tool_call: {
          id: "image-1",
          type: "image_gen",
          status: "completed",
          genResults: result,
          durationMs: 138600,
        },
      },
      {
        type: "tool_call",
        tool_call: {
          id: "image-1",
          type: "image_gen",
          status: "running",
          output: "late progress",
        },
      },
      { type: "text", content: "Ready" },
      {
        type: "tool_call",
        tool_call: {
          id: "image-2",
          type: "image_gen",
          status: "error",
          error: "failed",
        },
      },
    ],
  });
  const before = JSON.stringify(dto);
  const message = dtoToMessage(dto);
  assert.deepEqual(
    message.blocks?.map((b) => b.type),
    ["thinking", "tool_call", "text", "tool_call"],
  );
  const call = message.blocks![1].toolCall!;
  assert.equal(call.status, "completed");
  assert.deepEqual(call.genResults, result);
  assert.equal(call.durationMs, 138600);
  assert.equal(call.output, undefined);
  assert.equal(message.blocks![3].toolCall!.id, "image-2");
  assert.equal(
    JSON.stringify(dto),
    before,
    "hydration must not mutate API data",
  );
});

test("response versions restore each reply's blocks and duration", () => {
  const first = messageDTO({
    content: "first",
    generationDuration: 2,
    blocks: [{ type: "text", content: "first" }],
  });
  const second = messageDTO({
    content: "second",
    generationDuration: 4,
    blocks: [{ type: "text", content: "second" }],
  });
  const restored = dtoToMessage(
    messageDTO({
      ...first,
      responseVersions: [first, second],
      responseVersionIndex: 0,
    }),
  );
  assert.equal(restored.content, "first");
  assert.equal(restored.responseVersionIndex, 0);
  assert.deepEqual(
    restored.responseVersions?.map((v) => [
      v.content,
      v.generationDuration,
      v.blocks?.[0].content,
    ]),
    [
      ["first", 2, "first"],
      ["second", 4, "second"],
    ],
  );
});

test("reconnecting regeneration keeps the partial response out of archived versions", () => {
  const first = messageDTO({ content: "first" });
  const live = messageDTO({
    content: "partial",
    completionStatus: "streaming",
  });
  const restored = dtoToMessage({
    ...live,
    responseVersions: [first, live],
    responseVersionIndex: 1,
  });
  assert.equal(restored.content, "partial");
  assert.equal(restored.isStreaming, true);
  assert.equal(restored.responseVersionIndex, 1);
  assert.deepEqual(
    restored.responseVersions?.map((v) => v.content),
    ["first"],
  );
});

test("saving a temporary chat preserves all response versions and the selected index", async () => {
  const first = dtoToMessage(
    messageDTO({
      content: "first",
      blocks: [{ type: "text", content: "first" }],
    }),
  );
  const latest = dtoToMessage(
    messageDTO({
      content: "latest",
      blocks: [{ type: "text", content: "latest" }],
    }),
  );
  reset({
    conversations: [
      conversation("temp", {
        temporary: true,
        messages: [
          {
            ...first,
            responseVersions: [first, latest],
            responseVersionIndex: 0,
          },
        ],
      }),
    ],
  });
  let payload: Record<string, any> | undefined;
  const mock = installFetch((url, init) => {
    if (url === "/api/conversations/import-temporary") {
      payload = JSON.parse(String(init?.body));
      return jsonResponse({ conversation: conversation("temp"), messages: [] });
    }
    return jsonResponse({}, 404);
  });
  try {
    await useChatStore.getState().saveTemporaryConversation("temp");
    assert.equal(payload?.messages[0].content, "latest");
    assert.equal(payload?.messages[0].response_version_index, 0);
    assert.equal(payload?.messages[0].response_versions[0].content, "first");
    assert.equal(
      payload?.messages[0].response_versions[0].blocks[0].content,
      "first",
    );
    assert.equal(
      Boolean(useChatStore.getState().conversations[0].temporary),
      false,
    );
  } finally {
    mock.restore();
  }
});

test("editing an optimistic user message resolves its saved ID and activates only the edited path", async () => {
  const saved = messageDTO({
    id: "saved-user",
    role: "user",
    content: "original",
  });
  const edited = messageDTO({
    id: "edited-user",
    role: "user",
    content: "edited",
    promptVersions: [
      { id: "saved-user", content: "original" },
      { id: "edited-user", content: "edited" },
    ],
  });
  const originalPath = [
    dtoToMessage({ ...saved, id: "optimistic-user" }),
    dtoToMessage(messageDTO({ id: "old-reply", content: "old answer" })),
  ];
  reset({ conversations: [conversation("c1", { messages: originalPath })] });
  const mock = installFetch((url, init) => {
    if (url === "/api/conversations/c1")
      return jsonResponse({
        messages: [saved, messageDTO({ id: "old-reply" })],
      });
    assert.equal(url, "/api/conversations/c1/messages/saved-user/edit");
    assert.equal(init?.method, "POST");
    assert.deepEqual(JSON.parse(String(init?.body)), { content: "edited" });
    return jsonResponse([edited]);
  });
  try {
    const id = await useChatStore
      .getState()
      .editUserMessage("c1", "optimistic-user", "edited");
    assert.equal(id, "edited-user");
    const path = useChatStore.getState().conversations[0].messages;
    assert.deepEqual(
      path.map((m) => m.content),
      ["edited"],
    );
    assert.equal(path[0].promptVersions?.length, 2);
    assert.equal(originalPath[0].content, "original");
  } finally {
    mock.restore();
  }
});

test("a failed edit leaves the prompt, response and followups untouched", async () => {
  const user = messageDTO({ id: "user", role: "user", content: "original" });
  const originalPath = [
    dtoToMessage(user),
    dtoToMessage(messageDTO({ id: "reply", content: "answer" })),
    dtoToMessage(
      messageDTO({ id: "followup", role: "user", content: "followup" }),
    ),
  ];
  reset({ conversations: [conversation("c1", { messages: originalPath })] });
  const mock = installFetch((url) =>
    url === "/api/conversations/c1"
      ? jsonResponse({ messages: [user] })
      : jsonResponse({}, 409),
  );
  try {
    await assert.rejects(() =>
      useChatStore.getState().editUserMessage("c1", "user", "changed"),
    );
    assert.deepEqual(
      useChatStore.getState().conversations[0].messages,
      originalPath,
    );
  } finally {
    mock.restore();
  }
});

test("switching a prompt restores its corresponding followups and assistant versions", async () => {
  reset({
    conversations: [
      conversation("c1", {
        messages: [
          dtoToMessage(
            messageDTO({ id: "edited", role: "user", content: "edited" }),
          ),
        ],
      }),
    ],
  });
  const reply = messageDTO({
    id: "reply",
    content: "selected answer",
    responseVersions: [
      messageDTO({ content: "first answer" }),
      messageDTO({ content: "selected answer" }),
    ],
    responseVersionIndex: 1,
  });
  const restored = [
    messageDTO({ id: "original", role: "user", content: "original" }),
    reply,
    messageDTO({ id: "followup", role: "user", content: "followup" }),
  ];
  const mock = installFetch((url, init) => {
    assert.equal(url, "/api/conversations/c1/messages/edited/branch");
    assert.deepEqual(JSON.parse(String(init?.body)), {
      message_id: "original",
    });
    return jsonResponse(restored);
  });
  try {
    await useChatStore.getState().selectUserBranch("c1", "edited", "original");
    const path = useChatStore.getState().conversations[0].messages;
    assert.deepEqual(
      path.map((m) => m.content),
      ["original", "selected answer", "followup"],
    );
    assert.equal(path[1].responseVersionIndex, 1);
    assert.equal(path[1].responseVersions?.length, 2);
  } finally {
    mock.restore();
  }
});

test("streaming chats cannot be edited or switched", async () => {
  const mock = installFetch(() => {
    throw new Error("No network request expected");
  });
  try {
    for (const flags of [
      { temporary: true, isStreaming: true },
      { temporary: false, isStreaming: true },
    ]) {
      reset({
        conversations: [
          conversation("c1", { temporary: flags.temporary, messages: [] }),
        ],
      });
      const store = useChatStore.getState();
      const id = store.addMessage("c1", { role: "assistant", content: "" });
      store.setStreaming("c1", id, flags.isStreaming);
      await assert.rejects(() =>
        useChatStore.getState().editUserMessage("c1", "user", "edited"),
      );
      await assert.rejects(() =>
        useChatStore.getState().selectUserBranch("c1", "user", "other"),
      );
    }
  } finally {
    mock.restore();
  }
});

test("pending branch selection blocks competing mutations and releases its lock", async () => {
  reset({ conversations: [conversation("c1", { messages: [] })] });
  let release: (response: Response) => void = () => {};
  const response = new Promise<Response>((resolve) => {
    release = resolve;
  });
  const mock = installFetch(() => response);
  try {
    const switching = useChatStore
      .getState()
      .selectUserBranch("c1", "edited", "original");
    assert.equal(useChatStore.getState().isChangingBranch, true);
    await assert.rejects(() =>
      useChatStore.getState().selectUserBranch("c1", "edited", "other"),
    );
    await assert.rejects(() =>
      useChatStore.getState().editUserMessage("c1", "edited", "changed"),
    );
    release(jsonResponse([]));
    await switching;
    assert.equal(useChatStore.getState().isChangingBranch, false);
  } finally {
    mock.restore();
  }
});

test("temporary edits and branch switches never call the persistence API", async () => {
  const user = dtoToMessage(
    messageDTO({ id: "u", role: "user", content: "original" }),
  );
  const assistant = dtoToMessage(messageDTO({ id: "a", content: "answer" }));
  reset({
    conversations: [
      conversation("temp", { temporary: true, messages: [user, assistant] }),
    ],
  });
  let requests = 0;
  const mock = installFetch(() => {
    requests++;
    throw new Error("No persistence before Save");
  });
  try {
    const editedId = await useChatStore
      .getState()
      .editUserMessage("temp", "u", "edited");
    assert.deepEqual(
      useChatStore.getState().conversations[0].messages.map((m) => m.content),
      ["edited"],
    );
    await useChatStore.getState().selectUserBranch("temp", editedId, "u");
    assert.deepEqual(
      useChatStore.getState().conversations[0].messages.map((m) => m.content),
      ["original", "answer"],
    );
    assert.equal(requests, 0);
    assert.equal(useChatStore.getState().conversations[0].temporary, true);
  } finally {
    mock.restore();
  }
});

test("explicit Save includes hidden temporary branches and retains them after a failure", async () => {
  const user = dtoToMessage(
    messageDTO({ id: "u", role: "user", content: "original" }),
  );
  const assistant = dtoToMessage(messageDTO({ id: "a", content: "answer" }));
  reset({
    conversations: [
      conversation("temp", { temporary: true, messages: [user, assistant] }),
    ],
  });
  const editedId = await useChatStore
    .getState()
    .editUserMessage("temp", "u", "edited");
  let fail = true;
  let payload: Record<string, any> = {};
  const mock = installFetch((url, init) => {
    assert.equal(url, "/api/conversations/import-temporary");
    payload = JSON.parse(String(init?.body));
    return fail
      ? jsonResponse({}, 500)
      : jsonResponse({
          conversation: conversation("temp"),
          messages: [
            messageDTO({ id: "saved-edited", role: "user", content: "edited" }),
          ],
        });
  });
  try {
    await assert.rejects(() =>
      useChatStore.getState().saveTemporaryConversation("temp"),
    );
    assert.equal(useChatStore.getState().conversations[0].temporary, true);
    assert.equal(
      Object.keys(
        useChatStore.getState().conversations[0].temporaryMessageTree ?? {},
      ).length,
      3,
    );
    assert.deepEqual(
      payload.messages.map((m: any) => m.client_id),
      ["u", "a", editedId],
    );
    assert.equal(payload.active_leaf_client_id, editedId);
    assert.equal(payload.messages[1].parent_client_id, "u");
    assert.equal(payload.messages[2].attachment_source_client_id, "u");
    fail = false;
    await useChatStore.getState().saveTemporaryConversation("temp");
    const saved = useChatStore.getState().conversations[0];
    assert.equal(Boolean(saved.temporary), false);
    assert.equal(saved.temporaryMessageTree, undefined);
  } finally {
    mock.restore();
  }
});

test("discarding a temporary chat drops its in-memory branches without importing them", async () => {
  const user = dtoToMessage(
    messageDTO({ id: "u", role: "user", content: "original" }),
  );
  reset({
    activeConversationId: "temp",
    conversations: [
      conversation("temp", { temporary: true, messages: [user] }),
    ],
  });
  await useChatStore.getState().editUserMessage("temp", "u", "edited");
  const calls: string[] = [];
  const mock = installFetch(async (url) => {
    calls.push(url);
    return jsonResponse({ ok: true });
  });
  try {
    await useChatStore.getState().deleteConversation("temp");
    assert.equal(useChatStore.getState().conversations.length, 0);
    assert.equal(useChatStore.getState().activeConversationId, null);
    assert.deepEqual(calls, ["/api/chat/temporary/temp/discard"]);
  } finally {
    mock.restore();
  }
});

test("a failed chat list is reported, keeps the chats and recovers", async () => {
  const chat = { id: "kept", title: "Kept", messages: [], updatedAt: 1 };
  useChatStore.setState({
    conversations: [chat] as never,
    conversationsLoaded: false,
    conversationsError: null,
  });
  let down = true;
  const mock = installFetch(() =>
    down ? jsonResponse({}, 503) : jsonResponse({ conversations: [] }),
  );
  try {
    await useChatStore.getState().loadConversations();
    let state = useChatStore.getState();
    assert.equal(state.conversationsError, "HTTP 503");
    assert.equal(state.conversationsLoaded, false);
    assert.equal(state.isLoadingConversations, false);
    assert.equal(state.conversations.length, 1);

    down = false;
    await useChatStore.getState().loadConversations();
    state = useChatStore.getState();
    assert.equal(state.conversationsError, null);
    assert.equal(state.conversationsLoaded, true);
  } finally {
    mock.restore();
  }
});

test("a chat change that could not be saved is undone and reported", async () => {
  const store = useChatStore.getState();
  let status = 503;
  const mock = installFetch(() => jsonResponse({}, status));
  try {
    for (const [change, deleting] of [
      [() => store.renameConversation("a", "New"), false],
      [() => store.togglePinConversation("a"), false],
      [() => store.toggleArchiveConversation("a"), false],
      [() => store.deleteConversation("a"), true],
    ] as const) {
      reset({ conversations: [conversation("a", { title: "Tea" })] });
      status = 503;
      await change();
      const { conversations, failedChange } = useChatStore.getState();
      assert.deepEqual(failedChange, { title: "Tea", deleting });
      assert.equal(conversations[0].title, "Tea");
      assert.equal(conversations[0].pinned, false);
      assert.equal(conversations[0].archived, false);

      status = 200;
      await change();
      assert.equal(useChatStore.getState().failedChange, null);
    }
  } finally {
    mock.restore();
  }
});

import "./helpers/viteCompat.ts";
import assert from "node:assert/strict";
import test from "node:test";

import { useSandboxStore } from "../src/store/sandboxStore.ts";

type Reply = { status?: number; body: unknown };

/** Answers each request only when the test says so. */
function heldFetch() {
  const original = globalThis.fetch;
  const waiting = new Map<string, (reply: Reply) => void>();
  globalThis.fetch = ((url: string, init?: RequestInit) => {
    if (String(url).endsWith("/files"))
      return Promise.resolve(Response.json({ tree: [] }));
    const key = `${init?.method ?? "GET"} ${decodeURIComponent(String(url))}`;
    return new Promise<Response>((resolve) =>
      waiting.set(key, ({ status = 200, body }) =>
        resolve(Response.json(body, { status })),
      ),
    );
  }) as typeof fetch;
  return {
    answer: (key: string, reply: Reply) => waiting.get(key)!(reply),
    restore: () => {
      globalThis.fetch = original;
    },
  };
}

const read = (path: string) => `GET /api/sandboxes/s1/file?path=${path}`;
const open = () => {
  const { activeFile, activeFileContent, fileError } =
    useSandboxStore.getState();
  return { activeFile, activeFileContent, fileError };
};

test("a slow file does not show under the name of the next one", async () => {
  const server = heldFetch();
  useSandboxStore.setState({ sandboxId: "s1", activeFile: null });
  try {
    const { fetchFileContent } = useSandboxStore.getState();
    const first = fetchFileContent("/a.py");
    const second = fetchFileContent("/b.py");
    server.answer(read("/b.py"), { body: { content: "b" } });
    await second;
    server.answer(read("/a.py"), { body: { content: "a" } });
    await first;
    assert.deepEqual(open(), {
      activeFile: "/b.py",
      activeFileContent: "b",
      fileError: null,
    });
  } finally {
    server.restore();
  }
});

test("a slow save does not replace the file opened meanwhile", async () => {
  const server = heldFetch();
  useSandboxStore.setState({
    sandboxId: "s1",
    activeFile: "/a.py",
    activeFileContent: "a",
  });
  try {
    const saving = useSandboxStore.getState().saveFileContent("/a.py", "a2");
    useSandboxStore.setState({ activeFile: "/b.py", activeFileContent: "b" });
    server.answer("PUT /api/sandboxes/s1/file", { body: {} });
    await saving;
    assert.equal(open().activeFileContent, "b");
  } finally {
    server.restore();
  }
});

test("changing chat closes a file from another workspace", async () => {
  const server = heldFetch();
  useSandboxStore.setState({
    sandboxId: "s1",
    activeFile: "/a.py",
    activeFileContent: "a",
  });
  try {
    const loading = useSandboxStore.getState().loadForConversation("c2");
    server.answer("GET /api/sandboxes/conversation/c2", {
      body: { sandbox: null },
    });
    await loading;
    assert.equal(open().activeFile, null);
    assert.equal(open().activeFileContent, null);
  } finally {
    server.restore();
  }
});

test("a file that cannot be loaded says so", async () => {
  const server = heldFetch();
  useSandboxStore.setState({ sandboxId: "s1" });
  try {
    const loading = useSandboxStore.getState().fetchFileContent("/a.py");
    server.answer(read("/a.py"), { status: 500, body: {} });
    await loading;
    assert.equal(open().activeFileContent, null);
    assert.ok(open().fileError);
  } finally {
    server.restore();
  }
});

test("a refused upload is reported", async () => {
  const server = heldFetch();
  useSandboxStore.setState({ sandboxId: "s1" });
  try {
    const upload = useSandboxStore
      .getState()
      .uploadFile(new File(["x"], "big.zip"));
    server.answer("POST /api/sandboxes/s1/upload", {
      status: 413,
      body: { detail: "Upload exceeds the 25 MB limit" },
    });
    await assert.rejects(upload, /25 MB/);
  } finally {
    server.restore();
  }
});

test("a file list that cannot be loaded is not shown as empty", async () => {
  const original = globalThis.fetch;
  const detail = "The workspace needs Docker. Start Docker, then try again.";
  let works = false;
  globalThis.fetch = (async () =>
    works
      ? Response.json({ tree: [] })
      : Response.json({ detail }, { status: 503 })) as typeof fetch;
  useSandboxStore.setState({ sandboxId: "s1", fileTree: [], treeError: null });
  try {
    const { fetchFileTree } = useSandboxStore.getState();
    await fetchFileTree();
    assert.equal(useSandboxStore.getState().treeError?.message, detail);
    assert.equal(useSandboxStore.getState().isLoadingTree, false);
    works = true;
    await fetchFileTree();
    assert.equal(useSandboxStore.getState().treeError, null);
  } finally {
    globalThis.fetch = original;
  }
});

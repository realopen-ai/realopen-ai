"use strict";
// Builds the Mac app around a stand-in for the project, opens it and quits it:
// node test/built-app.js (macOS only, after npm ci). It touches nothing else.

const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const SOURCE = path.dirname(__dirname);
// The real path, as `ps` shows it.
const root = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "realopen-desktop-")),
);
const desktop = path.join(root, "desktop");
const bundle = path.join(desktop, "dist/RealOpen-AI.app");
const at = (name) => path.join(root, name);

// Stands in for the native version: a page, after a moment on the start screen.
const STARTER = `
const fs = require("node:fs");
const state = __dirname + "/data/native/run.json";
fs.mkdirSync(__dirname + "/data/native", { recursive: true });
console.log("[start] postgres — log: x");
const server = require("node:http").createServer((request, answer) => {
  answer.setHeader("Content-Type", "text/html");
  answer.end("<title>Stand-in</title><p id=page>It works</p>");
});
setTimeout(() => server.listen(0, "127.0.0.1", () => {
  const url = "http://127.0.0.1:" + server.address().port;
  fs.writeFileSync(state, JSON.stringify({ pid: process.pid, session: "s1", url }));
}), 4000);
process.on("SIGTERM", () => {
  fs.rmSync(state, { force: true });
  process.exit(0);
});
`;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function until(what, check, ms = 60_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const result = await check();
    if (result) return result;
    await wait(200);
  }
  throw new Error(`Timed out: ${what}`);
}

/** Evaluates an expression in the window's page; null while there is none. */
async function inPage(port, expression) {
  try {
    const answer = await fetch(`http://127.0.0.1:${port}/json`);
    const page = (await answer.json()).find(({ type }) => type === "page");
    const socket = new WebSocket(page.webSocketDebuggerUrl);
    try {
      return await new Promise((resolve, reject) => {
        setTimeout(() => reject(new Error("no answer")), 5000).unref();
        socket.onerror = reject;
        socket.onclose = reject;
        socket.onopen = () =>
          socket.send(
            JSON.stringify({
              id: 1,
              method: "Runtime.evaluate",
              params: { expression, returnByValue: true },
            }),
          );
        socket.onmessage = ({ data }) =>
          resolve(JSON.parse(data).result?.result?.value ?? null);
      });
    } finally {
      socket.close();
    }
  } catch {
    return null; // the page is just changing
  }
}

function build() {
  fs.cpSync(SOURCE, desktop, {
    recursive: true,
    filter: (file) =>
      !["node_modules", "dist"].includes(path.relative(SOURCE, file)),
  });
  fs.symlinkSync(
    path.join(SOURCE, "node_modules"),
    path.join(desktop, "node_modules"),
  );
  fs.writeFileSync(at("starter.js"), STARTER);
  fs.mkdirSync(at("scripts"));
  fs.writeFileSync(
    at("scripts/start-native.sh"),
    `exec "${process.execPath}" "${at("starter.js")}"\n`,
  );
  execFileSync(process.execPath, ["build.js"], {
    cwd: desktop,
    stdio: "inherit",
  });
}

function checkBundle() {
  execFileSync("codesign", ["--verify", "--deep", "--strict", bundle]);
  const info = JSON.parse(
    execFileSync("plutil", [
      ...["-convert", "json", "-o", "-"],
      path.join(bundle, "Contents/Info.plist"),
    ]),
  );
  assert.equal(info.CFBundleIdentifier, "ai.realopen.desktop");
  // Ours, not the general one that comes with Electron.
  assert.match(info.NSMicrophoneUsageDescription ?? "", /^RealOpen-AI /);
  assert.equal(info.NSCameraUsageDescription, undefined);
}

const leftovers = () =>
  execFileSync("ps", ["-axww", "-o", "pid=,command="], { encoding: "utf8" })
    .split("\n")
    .filter((line) => line.includes(root));

async function openAndQuit() {
  const env = { ...process.env, REALOPEN_DESKTOP_DATA: at("settings") };
  delete env.NODE_OPTIONS;
  const app = spawn(
    path.join(bundle, "Contents/MacOS/RealOpen-AI"),
    ["--remote-debugging-port=0"],
    { env, stdio: ["ignore", "ignore", "pipe"] },
  );
  let output = "";
  let ended = null;
  app.stderr.on("data", (data) => (output += data));
  app.on("exit", (code, signal) => (ended = { code, signal }));
  const running = () => assert.equal(ended, null, "The app ended by itself");
  try {
    const port = await until("the window's program", () => {
      running();
      return output.match(/DevTools listening on ws:\/\/[^:]+:(\d+)/)?.[1];
    });
    const seen = (what, expression) =>
      until(what, () => {
        running();
        return inPage(port, expression);
      });
    await seen(
      "a step on the start screen",
      `location.protocol === "file:" && document.body.innerText.includes("…")`,
    );
    console.log("The start screen shows the step");
    await seen(
      "the app's page",
      `document.querySelector("#page")?.innerText === "It works"`,
    );
    console.log("The app's page is open");
    app.kill("SIGTERM");
    await until("the end of the app", () => ended, 30_000);
    assert.deepEqual(ended, { code: 0, signal: null });
    await until("no leftover program", () => !leftovers().length, 10_000);
    console.log("It quit and left nothing running");
  } catch (error) {
    console.error(output, "\nStill running:", leftovers());
    throw error;
  } finally {
    if (!ended) app.kill("SIGKILL");
  }
}

async function main() {
  try {
    build();
    checkBundle();
    await openAndQuit();
  } finally {
    // Only programs from this test's own folder.
    for (const line of leftovers()) {
      try {
        process.kill(parseInt(line, 10), "SIGKILL");
      } catch {
        // It has just ended.
      }
    }
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 5 });
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

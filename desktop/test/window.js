"use strict";
// Opens a finished app the way a person does, and looks into its window.

const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");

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

/** Running programs with one of these folders in their command. */
function leftovers(...folders) {
  const ours = (line) => folders.some((folder) => line.includes(folder));
  if (process.platform === "win32") {
    const list = execFileSync(
      "powershell",
      [
        "-NoProfile",
        "-Command",
        'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId) $($_.CommandLine)" }',
      ],
      { encoding: "utf8" },
    );
    return list
      .split(/\r?\n/)
      .filter((line) => ours(line) && !line.includes("Get-CimInstance"));
  }
  return execFileSync("ps", ["-axww", "-o", "pid=,command="], {
    encoding: "utf8",
  })
    .split("\n")
    .filter(ours);
}

/** Only programs from the test's own folders. */
function endLeftovers(...folders) {
  for (const line of leftovers(...folders)) {
    try {
      process.kill(parseInt(line, 10), "SIGKILL");
    } catch {
      // It has just ended.
    }
  }
}

/**
 * Opens the app, runs `look({ seen, port })`, asks the app to quit and checks
 * that nothing of it still runs. `seen(what, expression, ms)` waits until the
 * expression is true in the window.
 */
async function openAndQuit({ program, args = [], env, folders }, look) {
  env = { ...process.env, ...env };
  delete env.NODE_OPTIONS;
  const app = spawn(program, ["--remote-debugging-port=0", ...args], {
    env,
    stdio: ["ignore", "ignore", "pipe"],
  });
  let output = "";
  let ended = null;
  app.stderr.on("data", (data) => (output += data));
  app.on("error", (error) => (ended = { error }));
  app.on("exit", (code, signal) => (ended = { code, signal }));
  const running = () => assert.equal(ended, null, "The app ended by itself");
  try {
    const port = await until("the window's program", () => {
      running();
      return output.match(/DevTools listening on ws:\/\/[^:]+:(\d+)/)?.[1];
    });
    const seen = (what, expression, ms) =>
      until(
        what,
        () => {
          running();
          return inPage(port, expression);
        },
        ms,
      );
    await look({ seen, port });
    // Windows cannot ask a program to quit: close the window like a person.
    if (process.platform === "win32") await inPage(port, "window.close()");
    else app.kill("SIGTERM");
    await until("the end of the app", () => ended, 60_000);
    assert.deepEqual(ended, { code: 0, signal: null });
    await until(
      "no leftover program",
      () => !leftovers(...folders).length,
      10_000,
    );
    console.log("It quit and left nothing running");
  } catch (error) {
    console.error(output, "\nStill running:", leftovers(...folders));
    throw error;
  } finally {
    if (!ended) app.kill("SIGKILL");
  }
}

module.exports = { endLeftovers, inPage, leftovers, openAndQuit, until, wait };

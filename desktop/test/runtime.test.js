"use strict";
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const {
  Runtime,
  backup,
  homeFolder,
  installed,
  reasonOf,
  searchPath,
  stepOf,
} = require("../runtime.js");

// Stands in for scripts/start-native.sh.
const STARTER = `
const fs = require("node:fs");
const [mode, root] = process.argv.slice(2);
const at = (name) => root + "/data/native/" + name;
console.log("[start] postgres — log: x");
if (mode === "broken") {
  console.error("\\u001b[31m[error]\\u001b[0m Native startup failed: Port 8000 is already occupied");
  process.exit(1);
}
process.on("SIGTERM", () => {
  fs.writeFileSync(root + "/stopped", "signal");
  fs.rmSync(at("run.json"), { force: true });
  process.exit(0);
});
const ready = () => {
  fs.writeFileSync(at("run.json"), JSON.stringify({ pid: process.pid, session: "s1", url: "http://app" }));
  if (mode === "crash") setTimeout(() => process.exit(3), 300);
};
if (mode !== "slow") setTimeout(ready, 700);
setInterval(() => {
  if (fs.existsSync(at("stop.json"))) {
    fs.writeFileSync(root + "/stopped", "file");
    process.exit(0);
  }
}, 50);
`;

function setup(t, mode) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "desktop-"));
  fs.mkdirSync(path.join(root, "data/native"), { recursive: true });
  fs.writeFileSync(path.join(root, "starter.js"), STARTER);
  const command = [process.execPath, path.join(root, "starter.js"), mode, root];
  // A failed check must not leave a starter behind: the tests would never end.
  t.after(() => {
    for (const runtime of made) {
      runtime.stopping = true;
      if (runtime.child) runtime.child.kill("SIGKILL");
    }
  });
  const made = [];
  const make = (healthy = true) => {
    const runtime = new Runtime({
      root,
      command,
      ours: path.join(root, "own/run"),
      fetch: async () => ({ ok: healthy }),
    });
    made.push(runtime);
    return runtime;
  };
  return {
    root,
    command,
    make,
    stopped: () => fs.readFileSync(`${root}/stopped`, "utf8"),
  };
}

test("starts the app, reports each step and stops it", async (t) => {
  const { make, stopped } = setup(t, "normal");
  const runtime = make();
  const steps = [];
  runtime.on("progress", ({ step }) => steps.push(step));
  runtime.start();
  assert.deepEqual(await once(runtime, "ready"), ["http://app"]);
  assert.ok(steps.includes("database"));
  await runtime.stop();
  assert.equal(stopped(), "signal");
});

test("says why the start failed", async (t) => {
  const runtime = setup(t, "broken").make();
  runtime.start();
  assert.deepEqual(await once(runtime, "failed"), [
    "Port 8000 is already occupied",
  ]);
  await runtime.stop();
});

test("a starter that does not exist is a failure, not a crash", async (t) => {
  const { root } = setup(t, "normal");
  const runtime = new Runtime({
    root,
    ours: `${root}/run`,
    command: [`${root}/nothing`],
  });
  runtime.start();
  assert.match((await once(runtime, "failed"))[0], /ENOENT/);
});

test("stops in the middle of the start, without calling it a failure", async (t) => {
  const { make, stopped } = setup(t, "slow");
  const runtime = make();
  runtime.on("failed", () => assert.fail("not a failure"));
  runtime.start();
  while (runtime.output().length === 0)
    await new Promise((done) => setTimeout(done, 20));
  await new Promise((done) => setTimeout(done, 100));
  await runtime.stop();
  assert.equal(stopped(), "signal");
});

test("notices when the app ends by itself", async (t) => {
  const runtime = setup(t, "crash").make();
  runtime.start();
  await once(runtime, "ready");
  await once(runtime, "failed");
  assert.equal(runtime.url, null);
});

test("shows a run from a terminal and leaves it running", async (t) => {
  const { root, command, make } = setup(t, "normal");
  const terminal = spawn(command[0], command.slice(1));
  while (!fs.existsSync(`${root}/data/native/run.json`))
    await new Promise((done) => setTimeout(done, 20));
  const runtime = make();
  runtime.start();
  assert.deepEqual(await once(runtime, "ready"), ["http://app"]);
  await runtime.stop();
  assert.equal(terminal.exitCode, null);
  terminal.kill("SIGKILL");
});

test("stops a run that this app had started before it crashed", async (t) => {
  const { make, stopped } = setup(t, "normal");
  const before = make();
  before.start();
  await once(before, "ready");
  before.stopping = true; // gone without stopping it
  const after = make();
  after.start();
  await once(after, "ready");
  assert.equal(after.child, null);
  await after.stop();
  assert.equal(stopped(), "file");
});

test("ignores the state file of a run that is gone", async (t) => {
  const { root, make } = setup(t, "normal");
  fs.writeFileSync(
    `${root}/data/native/run.json`,
    JSON.stringify({ pid: 2 ** 30, session: "old", url: "http://old" }),
  );
  const runtime = make();
  assert.equal(await runtime.running(), null);
});

test("reads only what is new in the log", (t) => {
  const { make } = setup(t, "normal");
  const runtime = make();
  fs.mkdirSync(path.dirname(runtime.log), { recursive: true });
  const long = "é".repeat(50_000); // longer than one read, split inside a letter
  fs.writeFileSync(runtime.log, `a${long}\n[start] postgres — x\nhal`);
  const news = runtime.news();
  assert.deepEqual(news.next().value, [`a${long}`, "[start] postgres — x"]);
  assert.deepEqual(news.next().value, []);
  fs.appendFileSync(runtime.log, "f\n10%\r20%\r");
  assert.deepEqual(news.next().value, ["half", "10%", "20%"]);
  assert.equal(stepOf(["half"], "database"), "database");
  news.return();
});

test("reads the starter's output", () => {
  assert.equal(stepOf([]), "prepare");
  assert.equal(
    stepOf([
      "[run] npm ci",
      "[start] postgres — log: a",
      "[start] backend — b",
    ]),
    "app",
  );
  assert.equal(
    reasonOf(["one", "[error] Native startup failed: two", "three"]),
    "two",
  );
  assert.equal(reasonOf([]), "");
  assert.equal(searchPath("/mine:/usr/bin").split(":")[0], "/mine");
  assert.ok(searchPath().includes("/opt/homebrew/bin"));
});

test("each system has its own place for the data", () => {
  const home = (system, env = {}) => homeFolder(system, env, "/me");
  assert.equal(home("darwin"), "/me/Library/Application Support/RealOpen-AI");
  assert.equal(home("linux"), "/me/.local/share/realopen-ai");
  assert.equal(home("linux", { XDG_DATA_HOME: "/d" }), "/d/realopen-ai");
  assert.equal(home("win32", { LOCALAPPDATA: "/l" }), "/l/RealOpen-AI");
  assert.equal(home("linux", { REALOPEN_HOME: "/x" }), "/x");
});

test("the installed app brings its programs and keeps its data elsewhere", () => {
  const mac = installed("/App/runtime", "/Users/me/Data", false);
  assert.equal(mac.root, "/Users/me/Data");
  assert.deepEqual(mac.command, [
    path.join("/App/runtime", "env/bin/python3"),
    path.join("/App/runtime", "scripts/run-native.py"),
  ]);
  assert.equal(mac.env.REALOPEN_HOME, "/Users/me/Data");
  assert.match(installed("/App", "/D", true).command[0], /env\/python\.exe$/);
});

test("the backup tool reports its progress and its reason", async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "realopen-tool-"));
  fs.writeFileSync(
    path.join(folder, "backup.py"),
    `console.log("Checking " + process.argv[2] + process.env.WHERE);
if (process.argv[2] === "bad") { console.error("[error] It is damaged."); process.exit(1); }`,
  );
  const app = {
    command: [process.execPath, path.join(folder, "run-native.py")],
    env: { WHERE: "!" },
  };
  // Node.js runs the stand-in although it is called .py.
  const seen = [];
  assert.deepEqual(
    await backup(app, ["good"], (line) => seen.push(line)).finished,
    ["Checking good!"],
  );
  assert.deepEqual(seen, ["Checking good!"]);
  await assert.rejects(
    backup(app, ["bad"]).finished,
    /^Error: It is damaged\.$/,
  );
  fs.rmSync(folder, { recursive: true });
});

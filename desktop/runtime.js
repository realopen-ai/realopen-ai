"use strict";
// Starts and stops the native version of the app: the same program as
// scripts/start-native.sh in a terminal, with the same data.

const { spawn } = require("node:child_process");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { StringDecoder } = require("node:string_decoder");
const { randomUUID } = require("node:crypto");

const POLL_MS = 300;
const STOP_MS = 60_000;
const WINDOWS = process.platform === "win32";

// What the starter prints, and the step that begins with it.
const STEPS = [
  [/^\[run\] Saving a backup before the update/, "saving"],
  [/^\[start\] postgres\b/, "database"],
  [/^\[start\] (ollama|host-runtime)\b/, "models"],
  [/^\[start\] backend\b/, "app"],
];

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === "EPERM";
  }
}

function lines(text) {
  return text
    .replace(/\u001b\[[0-9;]*m/g, "")
    .split(/[\r\n]+/)
    .map((line) => line.trim())
    .filter(Boolean);
}

/** The step the start has reached, given its next lines and the step before. */
function stepOf(output, step = "prepare") {
  for (const line of output) {
    for (const [pattern, name] of STEPS) if (pattern.test(line)) step = name;
  }
  return step;
}

/** Why the start failed: its own error line, or the last thing it said. */
function reasonOf(output) {
  const errors = output.filter((line) => line.startsWith("[error]"));
  const line = errors.at(-1) ?? output.at(-1) ?? "";
  return line
    .replace(/^\[error\]\s*/, "")
    .replace(/^Native startup failed:\s*/, "");
}

/** Programs opened from the Finder do not get the terminal's PATH. */
function searchPath(current = "", windows = WINDOWS) {
  if (windows) return current; // nothing is missing there
  const usual = [
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
  ];
  const known = current.split(":").filter(Boolean);
  return [...known, ...usual.filter((folder) => !known.includes(folder))].join(
    ":",
  );
}

/** The environment for our programs; Windows calls PATH "Path". */
function environment(own) {
  const all = { ...process.env, ...own };
  if (!WINDOWS) all.PATH = searchPath(process.env.PATH);
  return all;
}

/**
 * Events: "progress" {step, detail}, "ready" url, "failed" reason.
 *
 * *ours* is a file that remembers which run this app started, so that one left
 * behind by a crash is still stopped on quitting, and one from a terminal is not.
 */
class Runtime extends EventEmitter {
  constructor({ root, ours, command, env = {}, fetch: get = fetch }) {
    super();
    this.root = root; // the folder with "data" in it
    this.env = env;
    this.ours = ours;
    this.command = command ?? [
      "/bin/bash",
      path.join(root, "scripts/start-native.sh"),
    ];
    this.get = get;
    this.log = path.join(root, "data/logs/native/desktop.log");
    this.child = null;
    this.exited = null;
    this.stopping = false;
    this.url = null;
  }

  state() {
    try {
      return JSON.parse(
        fs.readFileSync(path.join(this.root, "data/native/run.json"), "utf8"),
      );
    } catch {
      return null;
    }
  }

  async running() {
    const state = this.state();
    if (!state?.url || !alive(state.pid)) return null;
    try {
      const answer = await this.get(`${state.url}/api/health`, {
        signal: AbortSignal.timeout(3000),
      });
      return answer.ok ? state : null;
    } catch {
      return null;
    }
  }

  started(state) {
    try {
      return (
        Boolean(state) && fs.readFileSync(this.ours, "utf8") === state.session
      );
    } catch {
      return false;
    }
  }

  output() {
    try {
      return lines(fs.readFileSync(this.log, "utf8"));
    } catch {
      return [];
    }
  }

  /** The lines since the last call; an installation can write megabytes. */
  *news() {
    const file = fs.openSync(this.log, "r");
    const text = new StringDecoder("utf8");
    const part = Buffer.alloc(64 * 1024);
    let rest = "";
    let place = 0;
    try {
      while (true) {
        let size;
        while ((size = fs.readSync(file, part, 0, part.length, place)) > 0) {
          place += size;
          rest += text.write(part.subarray(0, size));
        }
        const end =
          Math.max(rest.lastIndexOf("\n"), rest.lastIndexOf("\r")) + 1;
        const complete = rest.slice(0, end);
        rest = rest.slice(end);
        yield lines(complete);
      }
    } finally {
      fs.closeSync(file);
    }
  }

  async start() {
    this.url = null;
    this.stopping = false;
    const already = await this.running();
    if (already) return this.follow(already);
    if (this.stopping) return;

    fs.mkdirSync(path.dirname(this.log), { recursive: true });
    // A file, not a pipe: the app goes on if this window's program crashes.
    const log = fs.openSync(this.log, "w");
    const [program, ...args] = this.command;
    this.session = randomUUID();
    const child = spawn(program, args, {
      cwd: this.root,
      // A group of its own, to stop an installation with its helpers. Windows
      // would open a terminal for it.
      detached: !WINDOWS,
      windowsHide: true,
      env: environment({ ...this.env, REALOPEN_SESSION: this.session }),
      stdio: ["ignore", log, log],
    });
    fs.closeSync(log);
    this.child = child;
    this.exited = new Promise((resolve) => {
      child.once("error", (error) => {
        fs.appendFileSync(this.log, `[error] ${error.message}\n`);
        resolve();
      });
      child.once("exit", resolve);
    });
    let gone = false;
    this.exited.then(() => (gone = true));

    const news = this.news();
    let first = true;
    let step;
    while (!gone && !this.stopping) {
      const state = this.state();
      if (state && state.pid === child.pid) {
        fs.mkdirSync(path.dirname(this.ours), { recursive: true });
        fs.writeFileSync(this.ours, state.session);
        news.return();
        return this.follow(state);
      }
      const output = news.next().value;
      if (output.length || first) {
        first = false;
        step = stepOf(output, step);
        this.emit("progress", { step, detail: output.at(-1) ?? "" });
      }
      await Promise.race([wait(POLL_MS), this.exited]);
    }
    news.return();
    if (!this.stopping) this.fail();
  }

  fail() {
    this.child = null;
    this.url = null;
    this.emit("failed", reasonOf(this.output()));
  }

  /** Report the address, then notice when the app ends by itself. */
  async follow(state) {
    this.url = state.url;
    this.emit("ready", state.url);
    while (!this.stopping && alive(state.pid)) {
      await Promise.race([wait(1000), this.child ? this.exited : wait(1000)]);
      if (this.child && this.child.exitCode !== null) break;
      if (this.child && this.child.signalCode !== null) break;
    }
    if (!this.stopping) this.fail();
  }

  askToStop(session) {
    const folder = path.join(this.root, "data/native");
    fs.mkdirSync(folder, { recursive: true });
    fs.writeFileSync(
      path.join(folder, "stop.json"),
      JSON.stringify({ session }),
    );
  }

  /** Stop what this app started. A run from a terminal stays. */
  async stop() {
    this.stopping = true;
    const deadline = Date.now() + STOP_MS;
    if (this.child) {
      try {
        if (WINDOWS) this.askToStop(this.session);
        else process.kill(-this.child.pid, "SIGTERM");
      } catch {
        return; // it has ended already
      }
      let gone = false;
      this.exited.then(() => (gone = true));
      while (!gone && Date.now() < deadline)
        await Promise.race([this.exited, wait(POLL_MS)]);
      this.child = null;
      return;
    }
    const state = this.state();
    if (!this.started(state) || !alive(state.pid)) return;
    this.askToStop(state.session);
    while (alive(state.pid) && Date.now() < deadline) await wait(POLL_MS);
  }
}

/**
 * The backup tool of the installed app. `finished` resolves with everything it
 * said and rejects with the reason; `stop()` ends it, and it tidies up first.
 */
function backup({ command, env }, args, progress = () => {}) {
  const [python, starter] = command;
  const tool = path.join(path.dirname(starter), "backup.py");
  const child = spawn(python, [tool, ...args], {
    env: environment(env),
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  let text = "";
  for (const stream of [child.stdout, child.stderr]) {
    stream.setEncoding("utf8");
    stream.on("data", (part) => {
      text += part;
      progress(lines(text).at(-1) ?? "");
    });
  }
  const finished = new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("close", (code) =>
      code === 0
        ? resolve(lines(text))
        : reject(new Error(reasonOf(lines(text)))),
    );
  });
  // Windows has no way to ask: it would end at once, in the middle of its work.
  return { finished, stop: () => WINDOWS || child.kill("SIGTERM") };
}

/** How to start the program inside the installed app, with its data elsewhere. */
function installed(folder, home, windows = process.platform === "win32") {
  const python = windows ? "env/python.exe" : "env/bin/python3";
  return {
    root: home,
    command: [
      path.join(folder, python),
      path.join(folder, "scripts/run-native.py"),
    ],
    env: {
      REALOPEN_HOME: home,
      // Python would otherwise keep files in the app, which breaks its signature.
      PYTHONDONTWRITEBYTECODE: "1",
      PYTHONUTF8: "1",
    },
  };
}

/** The installed app's own folder; the same as app_home() in scripts/native. */
function homeFolder(system, env, user) {
  if (env.REALOPEN_HOME) return env.REALOPEN_HOME;
  if (system === "darwin")
    return path.join(user, "Library/Application Support/RealOpen-AI");
  if (system === "win32")
    return path.join(
      env.LOCALAPPDATA || path.join(user, "AppData/Local"),
      "RealOpen-AI",
    );
  return path.join(
    env.XDG_DATA_HOME || path.join(user, ".local/share"),
    "realopen-ai",
  );
}

module.exports = {
  Runtime,
  backup,
  homeFolder,
  installed,
  lines,
  reasonOf,
  searchPath,
  stepOf,
};

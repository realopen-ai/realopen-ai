"use strict";
// Builds the Mac app around a stand-in for the project, opens it and quits it:
// node test/built-app.js (macOS only, after npm ci). It touches nothing else.

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const { endLeftovers, openAndQuit } = require("./window.js");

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

function build() {
  fs.cpSync(SOURCE, desktop, {
    recursive: true,
    filter: (file) =>
      !["node_modules", "dist"].includes(path.relative(SOURCE, file)),
  });
  // Not a link: only files of the package itself get into the app.
  fs.cpSync(
    path.join(SOURCE, "node_modules"),
    path.join(desktop, "node_modules"),
    {
      recursive: true,
      verbatimSymlinks: true,
      mode: fs.constants.COPYFILE_FICLONE,
    },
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

const openIt = () =>
  openAndQuit(
    {
      program: path.join(bundle, "Contents/MacOS/RealOpen-AI"),
      env: { REALOPEN_DESKTOP_DATA: at("settings") },
      folders: [root],
    },
    async ({ seen }) => {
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
      // Here `git pull` does the updates, so there is no choice to offer.
      await seen(
        "no choice about updates",
        `window.choice ?? (window.desktop.updates(true).then((answer) => (window.choice = answer === null)), false)`,
      );
    },
  );

async function main() {
  try {
    build();
    checkBundle();
    await openIt();
  } finally {
    endLeftovers(root);
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 5 });
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

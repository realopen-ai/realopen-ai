"use strict";
// Installs a finished installer like a person does, opens the app, uses it and
// quits it: node test/installed-app.js INSTALLER. Only for a computer that is
// thrown away afterwards, such as GitHub's; nothing else needs to be there.

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const { endLeftovers, leftovers, openAndQuit } = require("./window.js");

const installer = path.resolve(process.argv[2]);
const root = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "realopen-installed-")),
);
// With a space, like the real one on macOS.
const home = path.join(root, "Application Support");
const env = {
  REALOPEN_HOME: home,
  REALOPEN_DESKTOP_DATA: path.join(root, "settings"),
};

const run = (program, args, options) =>
  execFileSync(program, args, { stdio: "inherit", ...options });

/** Copies the app out of the disk image; returns its program and its parts. */
function installOnMac() {
  const disk = path.join(root, "disk");
  run("hdiutil", [
    ...["attach", "-nobrowse", "-readonly"],
    ...["-mountpoint", disk, installer],
  ]);
  const app = path.join(root, "Applications/RealOpen-AI.app");
  try {
    assert(fs.existsSync(path.join(disk, "Applications")), "Nowhere to drag");
    run("ditto", [path.join(disk, "RealOpen-AI.app"), app]);
  } finally {
    run("hdiutil", ["detach", "-force", disk]);
  }
  return {
    program: path.join(app, "Contents/MacOS/RealOpen-AI"),
    runtime: path.join(app, "Contents/Resources/runtime"),
    unchanged: () =>
      run("codesign", ["--verify", "--deep", "--strict", "--verbose=2", app], {
        stdio: "inherit",
      }),
  };
}

const memory = (folder) =>
  leftovers(folder).reduce((sum, line) => {
    try {
      const size = execFileSync("ps", ["-o", "rss=", "-p", parseInt(line, 10)]);
      return sum + Number(size) / 1024;
    } catch {
      return sum;
    }
  }, 0);

async function main() {
  const { program, runtime, unchanged } = installOnMac();
  unchanged();
  run(path.join(runtime, "env/bin/python3"), [
    "-B", // as the app does
    path.join(__dirname, "inside.py"),
    runtime,
  ]);
  const ask = (address) =>
    `(window.answers ??= {}, window.answers["${address}"] ??= (fetch("${address}").then(async (r) => (window.answers["${address}"] = r.status + " " + (await r.text()))), "")).slice(0, 4000)`;
  try {
    for (const turn of ["first", "second"]) {
      const start = Date.now();
      await openAndQuit({ program, env, folder: root }, async ({ seen }) => {
        await seen(
          "the app's page",
          `location.protocol === "http:" && document.querySelector("#root")?.innerText.length > 20`,
          240_000,
        );
        const seconds = Math.round((Date.now() - start) / 1000);
        console.log(`The ${turn} start took ${seconds} seconds`);
        for (const address of ["/api/documents", "/api/setup/hardware"]) {
          const answer = await seen(address, ask(address));
          assert.match(answer, /^200 /, `${address}: ${answer}`);
          console.log(address, answer.slice(0, 600));
        }
        console.log(`Memory in use: ${Math.round(memory(root))} MB`);
      });
    }
    unchanged();
    assert(fs.existsSync(path.join(home, "data/postgres")), "No database");
    console.log("The app is unchanged, and its data is in its own folder");
  } catch (error) {
    const log = path.join(home, "data/logs/native");
    for (const name of fs.existsSync(log) ? fs.readdirSync(log) : [])
      console.error(
        `--- ${name}\n${fs.readFileSync(path.join(log, name), "utf8").slice(-4000)}`,
      );
    throw error;
  } finally {
    endLeftovers(root);
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

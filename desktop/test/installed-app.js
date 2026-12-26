"use strict";
// Installs a finished installer like a person does, opens the app, uses it and
// quits it: node test/installed-app.js INSTALLER. Only for a computer that is
// thrown away afterwards, such as GitHub's; nothing else needs to be there.

const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const {
  endLeftovers,
  leftovers,
  openAndQuit,
  until,
  wait,
} = require("./window.js");
const { homeFolder } = require("../runtime.js");

const installer = path.resolve(process.argv[2]);
const root = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "realopen-installed-")),
);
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
    python: path.join(app, "Contents/Resources/runtime/env/bin/python3"),
    unchanged: () =>
      run("codesign", ["--verify", "--deep", "--strict", "--verbose=2", app]),
  };
}

/** The one file for every Linux: nothing is installed. */
function takeAppImage() {
  const program = path.join(root, "RealOpen-AI.AppImage");
  fs.copyFileSync(installer, program);
  fs.chmodSync(program, 0o755);
  run(program, ["--appimage-extract"], { cwd: root, stdio: "ignore" });
  const runtime = path.join(root, "squashfs-root/resources/runtime");
  return {
    program,
    runtime,
    python: path.join(runtime, "env/bin/python3"),
    folders: [root, "/.mount_"],
    unchanged() {},
  };
}

function installOnUbuntu() {
  run("sudo", ["apt-get", "install", "-y", "-q", installer]);
  const app = "/opt/RealOpen-AI";
  return {
    program: "/usr/bin/realopen-ai",
    runtime: path.join(app, "resources/runtime"),
    python: path.join(app, "resources/runtime/env/bin/python3"),
    folders: [root, app],
    unchanged: () => run("dpkg", ["--verify", "realopen-ai-desktop"]),
    remove() {
      run("sudo", ["apt-get", "remove", "-y", "-q", "realopen-ai-desktop"]);
      assert(!fs.existsSync(path.join(app, "resources")), "Not removed");
    },
  };
}

function installOnWindows() {
  run(installer, ["/S"]);
  const app = path.join(
    process.env.LOCALAPPDATA,
    "Programs/realopen-ai-desktop",
  );
  return {
    program: path.join(app, "RealOpen-AI.exe"),
    runtime: path.join(app, "resources/runtime"),
    python: path.join(app, "resources/runtime/env/python.exe"),
    folders: [root, app],
    unchanged() {},
    async remove() {
      run(path.join(app, "Uninstall RealOpen-AI.exe"), ["/S"]);
      const gone = () => !fs.existsSync(path.join(app, "resources"));
      await until("the end of the removal", gone, 120_000);
    },
  };
}

const install = {
  ".dmg": installOnMac,
  ".deb": installOnUbuntu,
  ".exe": installOnWindows,
}[path.extname(installer)];
const {
  program,
  runtime,
  python,
  unchanged,
  remove = () => {},
  folders = [root],
} = (install ?? takeAppImage)();

const memory = () =>
  leftovers(...folders).reduce((sum, line) => {
    const pid = parseInt(line, 10);
    try {
      if (process.platform !== "win32")
        return sum + execFileSync("ps", ["-o", "rss=", "-p", pid]) / 1024;
      const ask = `(Get-Process -Id ${pid}).WorkingSet64`;
      const size = execFileSync("powershell", ["-NoProfile", "-Command", ask]);
      return sum + size / 1024 ** 2;
    } catch {
      return sum;
    }
  }, 0);

/** Asks the running app, from its own page; true once the answer is there. */
function ask(address, options = {}) {
  const key = JSON.stringify([address, options.method, options.body]);
  return `(() => {
    const key = ${JSON.stringify(key)};
    const answers = (window.answers ??= {});
    if (!(key in answers)) {
      answers[key] = "";
      fetch(${JSON.stringify(address)}, ${JSON.stringify(options)}).then(async (answer) => {
        answers[key] = answer.status + " " + (await answer.text());
      });
    }
    return answers[key].slice(0, 4000);
  })()`;
}

const PROJECT = "Autumn garden";
const click = (index) =>
  `(document.querySelectorAll("#buttons button")[${index}]?.click(), true)`;
const page = `location.protocol === "http:" && document.querySelector("#root")?.innerText.length > 20`;

async function use({ home, settings, first }) {
  const start = Date.now();
  const env = { REALOPEN_HOME: home, REALOPEN_DESKTOP_DATA: settings };
  await openAndQuit({ program, env, folders }, async ({ seen }) => {
    if (first) {
      await seen(
        "the welcome",
        `document.querySelectorAll("#buttons button").length === 2`,
      );
      assert(!fs.existsSync(path.join(home, "data")), "It did not wait");
      await seen("the start button", click(0));
    }
    await seen("the app's page", page, 240_000);
    const seconds = Math.round((Date.now() - start) / 1000);
    console.log(`It was ready after ${seconds} seconds`);
    // Nobody has said yes yet, so the app does not look for updates.
    const choice = await seen(
      "the choice about updates",
      `window.choice ?? (window.desktop.updates().then((answer) => (window.choice = JSON.stringify(answer))), "")`,
    );
    assert.equal(choice, '{"automatic":false}');
    if (first) {
      const made = await seen(
        "a new project",
        ask("/api/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: PROJECT }),
        }),
      );
      assert.match(made, /^2/, made);
    }
    for (const address of ["/api/projects", "/api/setup/hardware"]) {
      const answer = await seen(address, ask(address));
      assert.match(answer, /^200 /, `${address}: ${answer}`);
      if (address === "/api/projects") assert(answer.includes(PROJECT), answer);
      else console.log(answer);
    }
    if (first) {
      // Web search is downloaded once the first setup is done.
      await seen(
        "the end of the setup",
        ask("/api/setup/complete", { method: "POST" }),
      );
      await seen(
        "web search",
        `(() => {
          if (!window.asking) {
            window.asking = setInterval(async () => {
              const answer = await fetch("/api/tools/use_websearch/runtime");
              window.search = (await answer.json()).searxng;
            }, 1000);
          }
          if (window.search?.status === "failed") throw new Error(window.search.error);
          return window.search?.status === "ready";
        })()`,
        240_000,
      );
      console.log("Web search was downloaded and runs");
    }
    console.log(`Memory in use: ${Math.round(memory())} MB`);
  });
}

/** Offers the same installer as version 999 and waits for the app to come back. */
async function update({ home, settings }) {
  const names = { ".AppImage": "latest-linux.yml", ".exe": "latest.yml" };
  const name = names[path.extname(installer)];
  if (!name) return; // the package asks for a password, and Macs for a person
  const about = fs
    .readFileSync(path.join(path.dirname(installer), name), "utf8")
    .replace(/^version: .*$/m, "version: 999.0.0");
  let taken = false;
  const server = http.createServer((request, answer) => {
    const wanted = decodeURIComponent(request.url.split("?")[0].slice(1));
    if (wanted === name) return answer.end(about);
    if (wanted !== path.basename(installer)) return answer.writeHead(404).end();
    taken = true;
    answer.setHeader("Content-Length", fs.statSync(installer).size);
    fs.createReadStream(installer).pipe(answer);
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  const env = {
    ...process.env,
    REALOPEN_HOME: home,
    REALOPEN_DESKTOP_DATA: settings,
    REALOPEN_TEST_UPDATES: `http://127.0.0.1:${server.address().port}`,
  };
  delete env.NODE_OPTIONS;
  fs.writeFileSync(
    path.join(settings, "updates.json"),
    JSON.stringify({ automatic: true }),
  );
  // Windows itself opens the new version, without the variables above. So it
  // uses the usual folder, which is empty here, and waits on its welcome page.
  const windows = process.platform === "win32";
  const usual = homeFolder(process.platform, process.env, os.homedir());
  const all = windows ? [...folders, usual] : folders;
  const opened = windows
    ? () =>
        leftovers(...folders).some((line) =>
          line.trimEnd().endsWith(" --updated"),
        )
    : () => fs.existsSync(path.join(home, "data/native/run.json"));
  assert(!opened(), "The app still runs");
  const old = path.join(runtime, "../from-the-old-version");
  if (windows) fs.writeFileSync(old, "");
  let ended = false;
  const app = spawn(program, [], { env, stdio: "ignore" });
  app.on("exit", () => (ended = true));
  try {
    await until("the end of the old version", () => ended, 300_000);
    assert(taken, "It did not download the new version");
    await until("the new version", opened, 600_000);
    if (windows) {
      assert(!fs.existsSync(old), "The files are the old ones");
      const done = () => !leftovers("realopen-ai-desktop-updater").length;
      await until("the end of the installer", done, 120_000);
    }
    console.log("It updated itself and opened again");
  } catch (error) {
    console.error("Running:", leftovers(...all));
    throw error;
  } finally {
    server.close();
    server.closeAllConnections();
    endLeftovers(...all);
    await wait(2000);
  }
}

async function main() {
  unchanged();
  const scripts = ["inside.py", ...(process.env.SPEECH ? ["speech.py"] : [])];
  for (const script of scripts)
    run(python, ["-B", path.join(__dirname, script), runtime], {
      env: { ...process.env, REALOPEN_HOME: path.join(root, "inside") },
    });
  // With a space, like the real one on macOS.
  const home = path.join(root, "Application Support");
  const other = path.join(root, "Other Computer");
  const settings = path.join(root, "settings");
  const tool = (where, ...args) =>
    run(python, ["-B", path.join(runtime, "scripts/backup.py"), ...args], {
      env: { ...process.env, REALOPEN_HOME: where },
    });
  try {
    await use({ home, settings, first: true });
    // As after an update by hand: the last start was an older version.
    const known = path.join(home, "data/native/version.json");
    assert(fs.existsSync(known), "The version is not remembered");
    fs.writeFileSync(known, JSON.stringify({ version: "0.0.9" }));
    await use({ home, settings });
    const backup = path.join(home, "backups/before-update-0.0.9.tar.gz");
    assert(fs.existsSync(backup), "No backup before the update");
    const saved = path.join(root, "saved");
    tool(home, "create", saved);
    tool(other, "bring", path.join(saved, fs.readdirSync(saved)[0]));
    await use({ home: other, settings });
    unchanged();
    await update({ home: other, settings });
    await remove();
    assert(fs.existsSync(path.join(home, "data/postgres")), "Data is gone");
    console.log("The app is unchanged, and its data is in its own folder");
  } catch (error) {
    const log = path.join(home, "data/logs/native");
    for (const name of fs.existsSync(log) ? fs.readdirSync(log) : [])
      console.error(
        `--- ${name}\n${fs.readFileSync(path.join(log, name), "utf8").slice(-4000)}`,
      );
    throw error;
  } finally {
    endLeftovers(...folders);
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

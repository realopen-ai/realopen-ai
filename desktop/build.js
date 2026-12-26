"use strict";
// npm run build        the window around this project folder, for this Mac
// npm run installer    the app with everything inside, from desktop/bundle.py

const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const mac = process.platform === "darwin";
const installer = process.argv.includes("--installer");
const bundle = path.join(__dirname, "bundle");
const dist = path.join(__dirname, "dist");

if (!installer && !mac) {
  console.error("The window around the project folder is only for macOS.");
  process.exit(1);
}
if (installer && !fs.existsSync(path.join(bundle, "bundle.json"))) {
  console.error("Run desktop/bundle.py first.");
  process.exit(1);
}

/** Electron's own texts for what the app never asks for. */
function cleanUp({ appOutDir, packager }) {
  if (!mac) return;
  const app = path.join(appOutDir, `${packager.appInfo.productFilename}.app`);
  const info = path.join(app, "Contents/Info.plist");
  for (const key of ["Camera", "BluetoothAlways", "BluetoothPeripheral"]) {
    try {
      execFileSync("plutil", ["-remove", `NS${key}UsageDescription`, info], {
        stdio: "pipe",
      });
    } catch {
      // This version of Electron does not have it.
    }
  }
}

const config = {
  appId: "ai.realopen.desktop",
  productName: "RealOpen-AI",
  directories: { output: installer ? dist : path.join(dist, "build") },
  files: [
    "package.json",
    "{main,preload,runtime,links,texts,start,updates}.js",
    "start.{html,css}",
    "icon.png",
    "project.json",
  ],
  npmRebuild: false,
  afterPack: cleanUp,
  mac: {
    icon: "icon.icns",
    category: "public.app-category.productivity",
    // A signature without a name, until there is an Apple certificate. The
    // usual way opens every file of the included programs at once and fails.
    sign: ({ app }) => {
      execFileSync("codesign", ["--force", "--deep", "--sign", "-", app], {
        stdio: "inherit",
      });
    },
    identity: "-",
    hardenedRuntime: false,
    extendInfo: {
      NSMicrophoneUsageDescription:
        "RealOpen-AI listens when you start a call or dictate a message.",
    },
    target: installer ? "dmg" : "dir",
  },
  win: { icon: "icon.png", target: "nsis" },
  nsis: {
    // For this person only, so it never asks for an administrator.
    oneClick: true,
    perMachine: false,
    artifactName: "RealOpen-AI-${version}-windows-${arch}.${ext}",
    deleteAppDataOnUninstall: false,
  },
  linux: {
    icon: "icon.png",
    category: "Utility",
    executableName: "realopen-ai",
    synopsis: "Private AI workspace on your own computer",
    description:
      "Chats, documents, study material and media with AI models that run on your own computer.",
    maintainer: "RealOpen-AI <realopen-ai@users.noreply.github.com>",
    target: ["AppImage", "deb"],
  },
  appImage: { artifactName: "RealOpen-AI-${version}-linux-${arch}.${ext}" },
  deb: { artifactName: "RealOpen-AI-${version}-ubuntu-${arch}.${ext}" },
  // Opens without libfuse2, which new systems do not have.
  toolsets: { appimage: "1.0.3" },
  dmg: {
    artifactName: "RealOpen-AI-${version}-mac-${arch}.${ext}",
    writeUpdateInfo: false,
  },
  // Where installed apps look for the next version. Building publishes nothing.
  publish: { provider: "github", owner: "realopen-ai", repo: "realopen-ai" },
};
if (installer) {
  config.extraResources = [{ from: "bundle", to: "runtime" }];
  config.extraMetadata = {
    version: JSON.parse(fs.readFileSync(path.join(bundle, "bundle.json")))
      .version,
  };
}

async function build() {
  // Otherwise an app from a pull request stays without any signature, and macOS
  // calls it damaged. This one needs no secrets.
  process.env.CSC_FOR_PULL_REQUEST ??= "true";
  const { build: make } = require("electron-builder");
  const project = path.join(__dirname, "project.json");
  if (installer) fs.rmSync(project, { force: true });
  else
    fs.writeFileSync(
      project,
      JSON.stringify({ root: path.dirname(__dirname) }),
    );
  try {
    const made = await make({
      projectDir: __dirname,
      config,
      publish: "never",
    });
    if (installer) return console.log(`\nReady:\n${made.join("\n")}`);
  } finally {
    fs.rmSync(project, { force: true });
  }
  const target = path.join(dist, "RealOpen-AI.app");
  const folder = process.arch === "arm64" ? "mac-arm64" : "mac";
  fs.rmSync(target, { recursive: true, force: true });
  fs.renameSync(path.join(dist, "build", folder, "RealOpen-AI.app"), target);
  fs.rmSync(path.join(dist, "build"), { recursive: true, force: true });
  console.log(
    `\nReady: ${target}\nMove it to Applications if you like, and open it.`,
  );
}

build().catch((error) => {
  console.error(error.message);
  process.exit(1);
});

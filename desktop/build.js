"use strict";
// Makes RealOpen-AI.app for this Mac. It uses the project folder it was built in.

const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

if (process.platform !== "darwin") {
  console.error("The desktop window is only available for macOS so far.");
  process.exit(1);
}

const FILES =
  /^\/($|package\.json$|(main|preload|runtime|links|texts|start)\.js$|start\.(html|css)$|icon\.png$)/;

async function build() {
  const { packager } = await import("@electron/packager");
  const work = path.join(__dirname, "dist/build");
  const [folder] = await packager({
    dir: __dirname,
    out: work,
    overwrite: true,
    name: "RealOpen-AI",
    appBundleId: "ai.realopen.desktop",
    platform: "darwin",
    arch: process.arch,
    icon: path.join(__dirname, "icon.icns"),
    ignore: (file) => file !== "" && !FILES.test(file),
    prune: false,
    quiet: true,
    extendInfo: {
      NSMicrophoneUsageDescription:
        "RealOpen-AI listens when you start a call or dictate a message.",
    },
    afterCopy: [
      async ({ buildPath }) => {
        const root = path.dirname(__dirname);
        fs.writeFileSync(
          path.join(buildPath, "project.json"),
          JSON.stringify({ root }),
        );
      },
    ],
  });
  const target = path.join(__dirname, "dist/RealOpen-AI.app");
  fs.rmSync(target, { recursive: true, force: true });
  fs.renameSync(path.join(folder, "RealOpen-AI.app"), target);
  fs.rmSync(work, { recursive: true, force: true });
  // Electron's own texts for what the app never asks for.
  const info = path.join(target, "Contents/Info.plist");
  for (const key of ["Camera", "BluetoothAlways", "BluetoothPeripheral"]) {
    execFileSync("plutil", ["-remove", `NS${key}UsageDescription`, info]);
  }
  // Only for this Mac: without a signature, Apple Silicon does not run it.
  execFileSync("codesign", ["--force", "--deep", "--sign", "-", target], {
    stdio: "pipe",
  });
  console.log(
    `\nReady: ${target}\nMove it to Applications if you like, and open it.`,
  );
}

build().catch((error) => {
  console.error(error.message);
  process.exit(1);
});

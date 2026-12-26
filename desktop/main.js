"use strict";
const {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  nativeTheme,
  screen,
  session,
  shell,
  systemPreferences,
} = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const { destination, permitted } = require("./links.js");
const { Runtime, installed } = require("./runtime.js");
const { TEXTS, language } = require("./texts.js");

const SLOW_MS = 15_000;

// Tests and a second installation keep their own settings.
if (process.env.REALOPEN_DESKTOP_DATA)
  app.setPath("userData", process.env.REALOPEN_DESKTOP_DATA);

let window = null;
let runtime = null;
let texts = TEXTS.en;
let name = "en";
let status = { step: "prepare", detail: "", reason: null, since: Date.now() };
let stopped = false;

/** The programs inside the installed app; null for the one around a project. */
function bundled() {
  const folder = path.join(process.resourcesPath, "runtime");
  return fs.existsSync(path.join(folder, "bundle.json")) ? folder : null;
}

/** What to start, and where its data is. */
function program() {
  const folder = bundled();
  if (folder)
    return installed(
      folder,
      process.env.REALOPEN_HOME ??
        path.join(app.getPath("appData"), "RealOpen-AI"),
    );
  const root = projectRoot();
  fs.accessSync(path.join(root, "scripts/start-native.sh"));
  return { root };
}

function projectRoot() {
  if (!app.isPackaged) return path.dirname(__dirname);
  return JSON.parse(
    fs.readFileSync(path.join(__dirname, "project.json"), "utf8"),
  ).root;
}

const appOrigin = () => (runtime?.url ? new URL(runtime.url).origin : null);
const boundsFile = () => path.join(app.getPath("userData"), "window.json");

function savedBounds() {
  try {
    const bounds = JSON.parse(fs.readFileSync(boundsFile(), "utf8"));
    const { workArea } = screen.getDisplayMatching(bounds);
    const visible =
      bounds.x < workArea.x + workArea.width - 80 &&
      bounds.x + bounds.width > workArea.x + 80 &&
      bounds.y >= workArea.y - 5 &&
      bounds.y < workArea.y + workArea.height - 40;
    return visible ? bounds : { width: bounds.width, height: bounds.height };
  } catch {
    return { width: 1280, height: 860 };
  }
}

function openAddress(target) {
  if (destination(target, appOrigin()) === "browser")
    shell.openExternal(target);
}

/** What the page and the windows it opens may do. */
function guard(contents) {
  contents.setWindowOpenHandler(({ url }) => {
    if (destination(url, appOrigin()) !== "app") {
      openAddress(url);
      return { action: "deny" };
    }
    return {
      action: "allow",
      overrideBrowserWindowOptions: { width: 1000, height: 760 },
    };
  });
  contents.on("will-navigate", (event, url) => {
    if (destination(url, appOrigin()) === "app") return;
    event.preventDefault();
    openAddress(url);
  });
  contents.on(
    "context-menu",
    (_event, { isEditable, editFlags, selectionText }) => {
      const items = isEditable
        ? [
            { role: "cut", label: texts.cut, enabled: editFlags.canCut },
            { role: "copy", label: texts.copy, enabled: editFlags.canCopy },
            { role: "paste", label: texts.paste, enabled: editFlags.canPaste },
            { type: "separator" },
            { role: "selectAll", label: texts.selectAll },
          ]
        : selectionText
          ? [{ role: "copy", label: texts.copy }]
          : [];
      if (items.length) Menu.buildFromTemplate(items).popup();
    },
  );
  // Without this, a page with unsaved changes keeps its window open in silence.
  contents.on("will-prevent-unload", (event) => {
    const leave = dialog.showMessageBoxSync(
      BrowserWindow.fromWebContents(contents),
      {
        type: "question",
        message: texts.leave,
        detail: texts.leaveDetail,
        buttons: [texts.leaveNo, texts.leaveYes],
        defaultId: 0,
        cancelId: 0,
      },
    );
    if (leave === 1) event.preventDefault();
  });
}

function showStatus() {
  if (!window || runtime?.url) return;
  const failed = status.reason !== null;
  const slow = Date.now() - status.since > SLOW_MS;
  let hint = slow ? texts.slow : "";
  if (failed) {
    hint = bundled() ? "" : texts.terminal;
    if (!bundled() && /Port \d+ is already occupied/.test(status.reason))
      hint = texts.occupied;
    if (status.missing) hint = texts.missing;
  }
  window.webContents.send("status", {
    language: name,
    failed,
    title: failed ? texts.failed : `${texts[status.step]}…`,
    hint,
    detail: failed ? status.reason : slow ? status.detail : "",
    retry: texts.retry,
    log: texts.log,
    quit: texts.quit,
  });
}

function load() {
  if (!window) return;
  if (runtime?.url) window.loadURL(runtime.url);
  else window.loadFile(path.join(__dirname, "start.html"));
}

function openWindow() {
  if (window) {
    if (window.isMinimized()) window.restore();
    window.show();
    return;
  }
  window = new BrowserWindow({
    ...savedBounds(),
    minWidth: 380,
    minHeight: 480,
    title: "RealOpen-AI",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#09090b" : "#fafafa",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      sandbox: true,
    },
  });
  window.on("close", () => {
    fs.writeFileSync(boundsFile(), JSON.stringify(window.getNormalBounds()));
  });
  // Closing frees the page's memory; the app goes on until it is quit.
  window.on("closed", () => (window = null));
  load();
}

function start() {
  status = { step: "prepare", detail: "", reason: null, since: Date.now() };
  let options;
  try {
    options = program();
  } catch (error) {
    status = { ...status, reason: error.path ?? "", missing: true };
    showStatus();
    return;
  }
  runtime = new Runtime({
    ...options,
    ours: path.join(app.getPath("userData"), "run"),
  });
  runtime.on("progress", (progress) => {
    Object.assign(status, progress);
    showStatus();
  });
  runtime.on("ready", load);
  runtime.on("failed", (reason) => {
    status.reason = reason;
    load();
  });
  runtime.start().catch((error) => {
    status.reason = error.message;
    load();
  });
}

function menu() {
  const item = (role, label) => ({ role, label });
  const line = { type: "separator" };
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      {
        label: "RealOpen-AI",
        submenu: [
          item("about", texts.about),
          line,
          item("hide", texts.hide),
          item("hideOthers", texts.hideOthers),
          line,
          item("quit", texts.quitApp),
        ],
      },
      {
        label: texts.edit,
        submenu: [
          item("undo", texts.undo),
          item("redo", texts.redo),
          line,
          item("cut", texts.cut),
          item("copy", texts.copy),
          item("paste", texts.paste),
          item("selectAll", texts.selectAll),
        ],
      },
      {
        label: texts.view,
        submenu: [
          item("reload", texts.reload),
          line,
          item("resetZoom", texts.actualSize),
          item("zoomIn", texts.zoomIn),
          item("zoomOut", texts.zoomOut),
          line,
          item("togglefullscreen", texts.fullScreen),
        ],
      },
      {
        label: texts.window,
        submenu: [
          { label: texts.newWindow, accelerator: "Cmd+N", click: openWindow },
          item("minimize", texts.minimize),
          item("close", texts.close),
          line,
          { label: texts.log, click: showLog },
        ],
      },
    ]),
  );
}

function showLog() {
  if (runtime) shell.openPath(runtime.log);
}

function permissions() {
  const origin = (address) => {
    try {
      return new URL(address).origin;
    } catch {
      return null;
    }
  };
  session.defaultSession.setPermissionCheckHandler(
    (_contents, permission, from, details) =>
      permitted(permission, origin(from), appOrigin(), [details.mediaType]),
  );
  session.defaultSession.setPermissionRequestHandler(
    async (contents, permission, done, details) => {
      const from = origin(details.requestingUrl ?? contents.getURL());
      if (!permitted(permission, from, appOrigin(), details.mediaTypes))
        return done(false);
      // macOS asks once for the whole app.
      done(
        permission !== "media" ||
          (await systemPreferences.askForMediaAccess("microphone")),
      );
    },
  );
}

if (!app.requestSingleInstanceLock()) {
  app.exit(0);
} else {
  app.on("second-instance", openWindow);
  app.on("activate", () => app.isReady() && openWindow());
  app.on("window-all-closed", () => {}); // stay in the Dock, as Mac apps do
  app.on("web-contents-created", (_event, contents) => guard(contents));
  app.on("will-quit", (event) => {
    if (stopped || !runtime) return;
    event.preventDefault();
    runtime.stop().finally(() => {
      stopped = true;
      // Later: Electron ignores a second quit while it still handles this one.
      setTimeout(() => app.quit(), 0);
    });
  });
  for (const signal of ["SIGTERM", "SIGINT", "SIGHUP"])
    process.on(signal, () => app.quit());

  ipcMain.on("start", (event, action) => {
    if (!event.senderFrame?.url.startsWith("file:")) return;
    if (action === "status") showStatus();
    if (action === "log") showLog();
    if (action === "quit") app.quit();
    if (action === "retry" && status.reason !== null) {
      start();
      showStatus();
    }
  });

  app.whenReady().then(() => {
    name = language(app.getPreferredSystemLanguages());
    texts = TEXTS[name];
    menu();
    permissions();
    openWindow();
    start();
    setInterval(() => status.reason === null && showStatus(), 5000).unref();
  });
}

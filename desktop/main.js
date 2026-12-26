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
const { Runtime, backup, homeFolder, installed } = require("./runtime.js");
const { TEXTS, language } = require("./texts.js");
const { Updates } = require("./updates.js");

const SLOW_MS = 15_000;
const MAC = process.platform === "darwin";
const home = homeFolder(process.platform, process.env, app.getPath("home"));

// Tests and a second installation keep their own settings.
if (process.env.REALOPEN_DESKTOP_DATA)
  app.setPath("userData", process.env.REALOPEN_DESKTOP_DATA);
// Apart from the data, and from the window around a project folder.
else if (bundled()) app.setPath("userData", path.join(home, "window"));

let window = null;
let runtime = null;
let texts = TEXTS.en;
let name = "en";
let status = { step: "prepare", detail: "", reason: null, since: Date.now() };
let stopped = false;
let updates = null;
let tool = null; // the backup tool, while it runs

/** The programs inside the installed app; null for the one around a project. */
function bundled() {
  const folder = path.join(process.resourcesPath, "runtime");
  return fs.existsSync(path.join(folder, "bundle.json")) ? folder : null;
}

/** What to start, and where its data is. */
function program() {
  const folder = bundled();
  if (folder) return installed(folder, home);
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
const origin = (address) => {
  try {
    return new URL(address).origin;
  } catch {
    return null;
  }
};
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
  if (status.welcome)
    return show({
      title: texts.welcome,
      hint: texts.welcomeHint,
      buttons: ["begin", "bring"],
    });
  const failed = status.reason !== null;
  if (status.bringing)
    return show(
      failed
        ? {
            title: texts.bringFailed,
            detail: status.reason,
            buttons: ["begin", "bring", "quit"],
          }
        : { busy: true, title: `${texts.bringing}…`, detail: status.detail },
    );
  const slow = Date.now() - status.since > SLOW_MS;
  let hint = slow ? texts.slow : "";
  if (failed) {
    hint = bundled() ? "" : texts.terminal;
    if (!bundled() && /Port \d+ is already occupied/.test(status.reason))
      hint = texts.occupied;
    if (status.missing) hint = texts.missing;
  }
  show({
    busy: !failed,
    title: failed ? texts.failed : `${texts[status.step]}…`,
    hint,
    detail: failed ? status.reason : slow ? status.detail : "",
    buttons: failed ? ["retry", "log", "quit"] : [],
  });
}

function show({ busy = false, title, hint = "", detail = "", buttons = [] }) {
  window.webContents.send("status", {
    language: name,
    ...{ busy, title, hint, detail },
    buttons: buttons.map((action) => ({ action, label: texts[action] })),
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
    ...(MAC ? {} : { icon: path.join(__dirname, "icon.png") }),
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

const PAGE = "https://github.com/realopen-ai/realopen-ai/releases/latest";

/** Only for the installed app: the one around a project follows `git pull`. */
function prepareUpdates() {
  if (!bundled() || !app.isPackaged) return;
  const test = process.env.REALOPEN_TEST_UPDATES; // where a test keeps a version
  updates = new Updates({
    file: path.join(app.getPath("userData"), "updates.json"),
    current: app.getVersion(),
    ask: async (version) => {
      if (test) return true;
      const { response } = await dialog.showMessageBox({
        type: "info",
        message: texts.updateFound.replace("{version}", version),
        detail: MAC ? texts.updateByHand : texts.updateDetail,
        buttons: [MAC ? texts.download : texts.update, texts.later],
        defaultId: 0,
        cancelId: 1,
      });
      return response === 0;
    },
    // Without an Apple certificate, macOS does not let an app replace itself.
    install: () => (MAC ? shell.openExternal(PAGE) : installUpdate(test)),
    ...(test && {
      fetch: async () => Response.json({ tag_name: "v999.0.0" }),
    }),
  });
  const look = () => updates.check().catch(() => {}); // not worth a message
  setTimeout(look, test ? 0 : 60_000).unref();
  setInterval(look, 6 * 60 * 60 * 1000).unref();
}

async function installUpdate(test) {
  const { autoUpdater } = require("electron-updater");
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  autoUpdater.logger = null;
  if (test) autoUpdater.setFeedURL({ provider: "generic", url: test });
  autoUpdater.on("error", () => {}); // also thrown below
  autoUpdater.on("download-progress", ({ percent }) =>
    window?.setProgressBar(percent / 100),
  );
  try {
    await autoUpdater.checkForUpdates();
    await autoUpdater.downloadUpdate();
  } finally {
    window?.setProgressBar(-1);
  }
  if (stopped || tool) return;
  // Everything has ended before the files are replaced.
  const before = runtime;
  runtime = null;
  load();
  tool = { finished: before?.stop() ?? Promise.resolve(), stop() {} };
  await tool.finished;
  tool = null;
  stopped = true;
  // Windows needs a few minutes: its installer shows that something happens.
  const silent = process.platform !== "win32";
  autoUpdater.quitAndInstall(silent, true);
}

/** Asked for in the menu, so it always answers. */
async function lookForUpdates() {
  let message = texts.upToDate;
  let detail = "";
  try {
    const result = await updates.check({ asked: true });
    if (result !== "none") return;
  } catch (error) {
    message = texts.updateFailed;
    detail = error.message;
  }
  dialog.showMessageBox({ type: "info", message, detail, buttons: [texts.ok] });
}

/** Whether the installed app has nothing yet, so that there is a choice. */
function isNew() {
  return (
    bundled() && !fs.existsSync(path.join(program().root, "data/postgres"))
  );
}

/** Asks what to bring over; nothing happens until something is chosen. */
async function chooseData() {
  openWindow();
  const { response } = await dialog.showMessageBox(window, {
    type: "question",
    message: texts.bringFrom,
    detail: texts.bringDetail,
    buttons: [texts.project, texts.backupFile, texts.cancel],
    defaultId: 0,
    cancelId: 2,
  });
  if (response === 2) return null;
  const { filePaths } = await dialog.showOpenDialog(window, {
    properties: [response === 0 ? "openDirectory" : "openFile"],
    filters:
      response === 1 ? [{ name: "RealOpen-AI", extensions: ["gz"] }] : [],
  });
  return filePaths[0] ?? null;
}

/** Copies data into the installed app, which is closed meanwhile. */
async function bringData() {
  if (tool) return;
  const source = await chooseData();
  if (!source || tool) return;
  status = { ...status, welcome: false, bringing: true };
  Object.assign(status, { detail: "", reason: null });
  const before = runtime;
  runtime = null;
  load();
  try {
    // Taken before waiting, so that quitting now waits for it too.
    tool = { finished: before?.stop() ?? Promise.resolve(), stop() {} };
    await tool.finished;
    if (stopped) return;
    tool = backup(program(), ["bring", source], (detail) => {
      status.detail = detail;
      showStatus();
    });
    await tool.finished;
    tool = null;
    start();
  } catch (error) {
    tool = null;
    status.reason = error.message;
  }
  showStatus();
}

async function saveBackup() {
  if (tool) return;
  openWindow();
  const { filePaths } = await dialog.showOpenDialog(window, {
    title: texts.saveBackup,
    buttonLabel: texts.saveHere,
    properties: ["openDirectory", "createDirectory"],
  });
  if (!filePaths[0] || tool) return;
  tool = backup(program(), ["create", filePaths[0]]);
  let result;
  try {
    const said = await tool.finished;
    const file = said
      .map((line) => line.match(/Backup saved: (.+) \(\d+ MB\)$/)?.[1])
      .find(Boolean);
    result = { file, message: texts.saved, detail: texts.savedDetail };
  } catch (error) {
    result = { message: texts.saveFailed, detail: error.message };
  } finally {
    tool = null;
  }
  if (stopped) return;
  const { file, message, detail } = result;
  const { response } = await dialog.showMessageBox({
    ...{ type: file ? "info" : "error", message, detail },
    buttons: file ? [texts.ok, texts.show] : [texts.ok],
  });
  if (response === 1) shell.showItemInFolder(file);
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
          ...(updates
            ? [
                { label: texts.lookForUpdates, click: lookForUpdates },
                {
                  label: texts.automaticUpdates,
                  type: "checkbox",
                  checked: updates.automatic,
                  click: ({ checked }) => (updates.automatic = checked),
                },
                line,
                { label: texts.saveBackup, click: saveBackup },
                { label: texts.bring, click: bringData },
                line,
              ]
            : []),
          ...(MAC
            ? [
                item("hide", texts.hide),
                item("hideOthers", texts.hideOthers),
                line,
              ]
            : []),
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
          ...(MAC
            ? [
                {
                  label: texts.newWindow,
                  accelerator: "Cmd+N",
                  click: openWindow,
                },
              ]
            : []),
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
        !MAC ||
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
  // Mac apps stay in the Dock; elsewhere there would be no way back.
  app.on("window-all-closed", () => MAC || app.quit());
  app.on("web-contents-created", (_event, contents) => guard(contents));
  app.on("will-quit", (event) => {
    if (stopped || (!runtime && !tool)) return;
    event.preventDefault();
    tool?.stop();
    Promise.allSettled([tool?.finished, runtime?.stop()]).finally(() => {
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
    if (action === "bring" && !runtime?.url) bringData();
    const begin = action === "begin" && (status.welcome || status.bringing);
    if (begin ? !tool : action === "retry" && status.reason !== null) {
      start();
      showStatus();
    }
  });

  ipcMain.handle("updates", (event, automatic) => {
    const { senderFrame: frame, sender } = event;
    if (!updates || !frame || frame !== sender.mainFrame) return null;
    if (!appOrigin() || origin(frame.url) !== appOrigin()) return null;
    if (typeof automatic === "boolean") {
      updates.automatic = automatic;
      menu(); // shows the same choice
    }
    return { automatic: updates.automatic };
  });

  app.whenReady().then(() => {
    name = language(app.getPreferredSystemLanguages());
    texts = TEXTS[name];
    prepareUpdates();
    menu();
    permissions();
    openWindow();
    if (isNew()) {
      status.welcome = true;
      showStatus();
    } else start();
    setInterval(() => status.reason === null && showStatus(), 5000).unref();
  });
}

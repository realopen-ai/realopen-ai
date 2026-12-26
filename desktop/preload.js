"use strict";
const { contextBridge, ipcRenderer } = require("electron");

if (location.protocol === "file:") {
  // The start page.
  contextBridge.exposeInMainWorld("start", {
    onStatus: (show) =>
      ipcRenderer.on("status", (_event, status) => show(status)),
    ask: (action) => ipcRenderer.send("start", action),
  });
} else {
  // The app itself gets a browser, and this one choice. The main process checks
  // who asks. Answers { automatic }, or null when `git pull` does the updates.
  contextBridge.exposeInMainWorld("desktop", {
    updates: (automatic) => ipcRenderer.invoke("updates", automatic),
  });
}

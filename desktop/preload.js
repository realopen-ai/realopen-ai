"use strict";
const { contextBridge, ipcRenderer } = require("electron");

// Only for the start page; the app itself gets nothing but a browser.
if (location.protocol === "file:") {
  contextBridge.exposeInMainWorld("start", {
    onStatus: (show) =>
      ipcRenderer.on("status", (_event, status) => show(status)),
    ask: (action) => ipcRenderer.send("start", action),
  });
}

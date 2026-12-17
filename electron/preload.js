"use strict";

const { contextBridge, ipcRenderer } = require("electron");

// Bridge for the custom Mica Fluent title bar in the served web UI.
contextBridge.exposeInMainWorld("cpmDesktop", {
  minimize: () => ipcRenderer.send("win:minimize"),
  toggleMaximize: () => ipcRenderer.send("win:toggle-maximize"),
  close: () => ipcRenderer.send("win:close"),
  onMaximizeChange: (callback) =>
    ipcRenderer.on("win:maximized", (_event, isMaximized) => callback(isMaximized)),
});

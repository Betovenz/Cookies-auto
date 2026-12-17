"use strict";

const { app, BrowserWindow, ipcMain, shell } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const net = require("net");
const path = require("path");

app.setName("Bluelink Profile Manager");

const PROJECT_ROOT = path.join(__dirname, "..");
const WEB_APP = path.join(PROJECT_ROOT, "web_app.py");

let pyProc = null;
let mainWindow = null;

const STARTUP_PAGE = `<!doctype html>
<html lang="th"><head><meta charset="utf-8"><style>
  body { display: grid; height: 100vh; margin: 0; place-items: center;
    color: #1c1f26; background: #f4f5f7; font: 600 15px "Segoe UI", sans-serif; }
  .loading { text-align: center; }
  .bar { width: 260px; height: 6px; margin-top: 16px; overflow: hidden;
    border-radius: 99px; background: #dce4f5; }
  .bar::before { display: block; width: 40%; height: 100%; border-radius: inherit;
    background: #2f5fd6; content: ""; animation: progress 1.2s ease-in-out infinite alternate; }
  @keyframes progress { from { transform: translateX(0); } to { transform: translateX(150%); } }
  @media (prefers-reduced-motion: reduce) { .bar::before { width: 100%; animation: none; } }
</style></head><body><div class="loading">กำลังเปิดโปรแกรม…<div class="bar"></div></div></body></html>`;

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

// Try a few common Python launchers; resolve to {cmd, args} that starts.
function pythonCandidates(port) {
  const script = [WEB_APP, "--no-browser", "--port", String(port)];
  return [
    { cmd: "pythonw.exe", args: script },
    { cmd: "python.exe", args: script },
    { cmd: "py.exe", args: ["-3", ...script] },
    { cmd: "python", args: script },
  ];
}

function startPython(port) {
  // Packaged app: run the bundled PyInstaller backend (no Python needed).
  if (app.isPackaged) {
    const exe = path.join(process.resourcesPath, "backend", "BluelinkProfileManager.exe");
    try {
      return spawn(exe, ["--no-browser", "--port", String(port)], {
        cwd: path.dirname(exe),
        windowsHide: true,
      });
    } catch (_error) {
      return null;
    }
  }
  // Dev: use a local Python interpreter to run web_app.py.
  for (const { cmd, args } of pythonCandidates(port)) {
    try {
      const proc = spawn(cmd, args, { cwd: PROJECT_ROOT, windowsHide: true });
      let failedImmediately = false;
      proc.on("error", () => { failedImmediately = true; });
      if (!failedImmediately) return proc;
    } catch (_error) {
      // try next candidate
    }
  }
  return null;
}

function waitForServer(port, timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const tick = () => {
      const req = http.get(
        { host: "127.0.0.1", port, path: "/health", timeout: 1000 },
        (res) => {
          res.resume();
          if (res.statusCode === 200) resolve();
          else retry();
        }
      );
      req.on("error", retry);
      req.on("timeout", () => { req.destroy(); retry(); });
    };
    const retry = () => {
      if (Date.now() >= deadline) reject(new Error("backend did not start in time"));
      else setTimeout(tick, 300);
    };
    tick();
  });
}

async function createWindow() {
  const port = await findFreePort();
  pyProc = startPython(port);
  if (!pyProc) {
    const { dialog } = require("electron");
    dialog.showErrorBox(
      "ไม่พบ Python",
      "ต้องติดตั้ง Python 3 และเปิด Add Python to PATH ก่อนใช้งานโปรแกรม"
    );
    app.quit();
    return;
  }

  mainWindow = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 940,
    minHeight: 560,
    show: false,
    frame: false,
    backgroundColor: "#f4f5f7",
    backgroundMaterial: "mica",
    icon: path.join(__dirname, "logo.ico"),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  // Open external links (link-confirmation etc.) in the real browser.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });

  const emitMaximized = () =>
    mainWindow.webContents.send("win:maximized", mainWindow.isMaximized());
  mainWindow.on("maximize", emitMaximized);
  mainWindow.on("unmaximize", emitMaximized);

  try {
    await mainWindow.loadURL(`data:text/html;charset=UTF-8,${encodeURIComponent(STARTUP_PAGE)}`);
    mainWindow.show();
    await waitForServer(port);
    if (mainWindow.isDestroyed()) return;
    await mainWindow.loadURL(`http://127.0.0.1:${port}/`);
  } catch (error) {
    const { dialog } = require("electron");
    dialog.showErrorBox("เริ่มโปรแกรมไม่สำเร็จ", String(error));
    app.quit();
    return;
  }
  emitMaximized();
}

ipcMain.on("win:minimize", () => mainWindow && mainWindow.minimize());
ipcMain.on("win:toggle-maximize", () => {
  if (!mainWindow) return;
  if (mainWindow.isMaximized()) mainWindow.unmaximize();
  else mainWindow.maximize();
});
ipcMain.on("win:close", () => mainWindow && mainWindow.close());

function stopPython() {
  if (pyProc && !pyProc.killed) {
    try { pyProc.kill(); } catch (_error) { /* ignore */ }
    pyProc = null;
  }
}

// Group under our own icon on the Windows taskbar instead of Electron's.
if (process.platform === "win32") app.setAppUserModelId("asia.bluelink.profilemanager");

app.whenReady().then(createWindow);
app.on("window-all-closed", () => { stopPython(); app.quit(); });
app.on("before-quit", stopPython);
process.on("exit", stopPython);

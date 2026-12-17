"use strict";

const fs = require("fs");
const path = require("path");
const { spawn, spawnSync } = require("child_process");

const electronDir = path.join(__dirname, "node_modules", "electron", "dist");
const sourceExe = path.join(electronDir, "electron.exe");
const brandedExe = path.join(electronDir, "BluelinkProfileManager.exe");
const icon = path.join(__dirname, "logo.ico");
const appBuilder = path.join(
  __dirname,
  "node_modules",
  "app-builder-bin",
  "win",
  process.arch,
  "app-builder.exe"
);

function fail(message) {
  process.stderr.write(`${message}\n`);
  process.exit(1);
}

for (const required of [sourceExe, icon, appBuilder]) {
  if (!fs.existsSync(required)) fail(`Required file not found: ${required}`);
}

const inputsChanged = !fs.existsSync(brandedExe)
  || fs.statSync(brandedExe).mtimeMs < Math.max(
    fs.statSync(sourceExe).mtimeMs,
    fs.statSync(icon).mtimeMs,
    fs.statSync(__filename).mtimeMs
  );

if (inputsChanged) {
  fs.copyFileSync(sourceExe, brandedExe);
  const editArgs = [
    brandedExe,
    "--set-version-string", "FileDescription", "Bluelink Profile Manager",
    "--set-version-string", "ProductName", "Bluelink Profile Manager",
    "--set-version-string", "InternalName", "BluelinkProfileManager",
    "--set-version-string", "OriginalFilename", "BluelinkProfileManager.exe",
    "--set-file-version", "1.0.0",
    "--set-product-version", "1.0.0",
    "--set-icon", icon
  ];
  const edited = spawnSync(appBuilder, ["rcedit", "--args", JSON.stringify(editArgs)], {
    cwd: __dirname,
    stdio: "inherit"
  });
  if (edited.error || edited.status !== 0) {
    try { fs.unlinkSync(brandedExe); } catch (_error) { /* ignore cleanup failure */ }
    fail(`Unable to brand development executable${edited.error ? `: ${edited.error.message}` : ""}`);
  }
}

if (process.argv.includes("--prepare-only")) process.exit(0);

const child = spawn(brandedExe, [__dirname], {
  cwd: __dirname,
  detached: true,
  stdio: "ignore",
  windowsHide: false
});
child.unref();

#!/usr/bin/env node
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.dirname(fileURLToPath(import.meta.url));
const submoduleDir = path.join(rootDir, "har-viewer");
const distDir = path.join(submoduleDir, "dist");
const outDir = path.join(rootDir, "har_viewer_static");

if (!fs.existsSync(path.join(submoduleDir, "package.json"))) {
  console.error("har-viewer submodule not initialized — run: git submodule update --init");
  process.exit(1);
}

if (!fs.existsSync(path.join(submoduleDir, "node_modules"))) {
  const installCmd = fs.existsSync(path.join(submoduleDir, "package-lock.json")) ? "ci" : "install";
  execFileSync("npm", [installCmd], { cwd: submoduleDir, stdio: "inherit" });
}

execFileSync("npm", ["exec", "--", "tsc", "-b"], { cwd: submoduleDir, stdio: "inherit" });
execFileSync("npm", ["exec", "--", "vite", "build", "--base=/"], { cwd: submoduleDir, stdio: "inherit" });

fs.rmSync(outDir, { recursive: true, force: true });
fs.cpSync(distDir, outDir, { recursive: true });

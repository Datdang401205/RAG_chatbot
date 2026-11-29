import { spawn } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const baseUrl = "http://127.0.0.1:3200";
const app = spawn(process.execPath, [path.join(root, "node_modules", "next", "dist", "bin", "next"), "start", "-p", "3200"], {
  cwd: root,
  stdio: "ignore",
});

function gzipSize(file) {
  return gzipSync(readFileSync(file), { level: 9 }).byteLength;
}

function localPath(url) {
  const trimmed = url.split("?")[0];
  const prefix = "/_next/";
  const index = trimmed.indexOf(prefix);
  return path.join(root, ".next", trimmed.slice(index + prefix.length));
}

async function waitFor(url, attempts = 60) {
  for (let index = 0; index < attempts; index += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }
  throw new Error(`Timed out: ${url}`);
}

try {
  await waitFor(baseUrl);
  const result = {};

  for (const route of ["/login", "/"]) {
    const html = await (await fetch(`${baseUrl}${route}`)).text();
    const scripts = [
      ...new Set(
        [...html.matchAll(/<script\b[^>]*>/g)]
          .map((match) => match[0])
          .filter((tag) => !/\bnomodule\b/i.test(tag))
          .map((tag) => tag.match(/src="([^"]+\.js)"/)?.[1])
          .filter((src) => Boolean(src)),
      ),
    ];
    const styles = [...new Set([...html.matchAll(/<link[^>]+href="([^"]+\.css)"/g)].map((match) => match[1]))];
    const files = scripts.map(localPath);
    const cssFiles = styles.map(localPath);
    const jsBytes = files.reduce((sum, file) => sum + gzipSize(file), 0);
    const cssBytes = cssFiles.reduce((sum, file) => sum + gzipSize(file), 0);
    result[route] = {
      jsGzipKiB: Number((jsBytes / 1024).toFixed(1)),
      cssGzipKiB: Number((cssBytes / 1024).toFixed(1)),
      totalGzipKiB: Number(((jsBytes + cssBytes) / 1024).toFixed(1)),
      jsFiles: files.map((file) => path.relative(root, file).replace(/\\/g, "/")),
    };
  }

  writeFileSync(path.join(root, "bundle-size.json"), `${JSON.stringify(result, null, 2)}\n`, "utf8");
  process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
} finally {
  app.kill("SIGTERM");
}

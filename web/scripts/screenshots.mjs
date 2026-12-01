import { spawn, spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = path.join(root, "screenshots");
const nextBin = path.join(root, "node_modules", "next", "dist", "bin", "next");
const apiUrl = "http://127.0.0.1:4020";
const appUrl = "http://127.0.0.1:3200";
const chromePath = process.env.CHROME_PATH ?? "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const viewports = {
  desktop: { width: 1440, height: 900 },
  mobile: { width: 360, height: 800 },
};

const mock = createServer((request, response) => {
  const url = request.url ?? "";
  const cors = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Authorization, Content-Type",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  };
  const json = (status, body) => {
    response.writeHead(status, { "Content-Type": "application/json", ...cors });
    response.end(JSON.stringify(body));
  };

  if (request.method === "OPTIONS") {
    response.writeHead(204, cors);
    response.end();
    return;
  }
  if (url.startsWith("/health")) return json(200, { ok: true, ready: true });
  if (url.startsWith("/auth/login")) return json(200, { token: "screenshot", user: { id: "u1", email: "demo@example.com" } });
  if (url.startsWith("/auth/me")) return json(200, { id: "u1", email: "demo@example.com" });
  if (url.startsWith("/stats")) {
    return json(200, {
      documents_ready: 1,
      chunks: 24,
      chat_model: "mock",
      embed_model: "mock",
      calls_today: 1,
      call_limit: 30,
    });
  }
  if (request.method === "GET" && url.startsWith("/documents")) {
    return json(200, [
      {
        id: "d1",
        filename: "vantara_annual_report_2025.pdf",
        status: "ready",
        size_bytes: 204800,
        n_pages: 12,
        n_chunks: 24,
        error: null,
        created_at: "2026-11-27T00:00:00Z",
        updated_at: "2026-11-27T00:00:00Z",
      },
    ]);
  }
  if (request.method === "POST" && url.startsWith("/documents")) {
    setTimeout(() => {
      response.writeHead(200, { "Content-Type": "application/json", ...cors });
      response.end("[]");
    }, 4000);
    return;
  }
  if (url.startsWith("/chat")) {
    const body = [
      'event: sources\ndata: [{"n":1,"source":"vantara_annual_report_2025.pdf","page":2,"score":0.9123,"text":"Revenue grew 18% year over year, driven by enterprise subscriptions."}]\n\n',
      'event: token\ndata: "Theo báo cáo thường niên, doanh thu tăng 18% so với năm trước, chủ yếu nhờ mảng đăng ký doanh nghiệp [1]."\n\n',
      'event: done\ndata: {"latency_ms":820,"ttft_ms":310}\n\n',
    ].join("");
    response.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", ...cors });
    response.end(body);
    return;
  }
  return json(404, { code: "not_found", message: "mock route missing" });
});

async function waitFor(url, attempts = 60) {
  for (let index = 0; index < attempts; index += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
  throw new Error(`Timed out: ${url}`);
}

async function prepare(page, theme, viewport) {
  await page.setViewportSize(viewport);
  await page.addInitScript(({ theme: selected }) => {
    localStorage.setItem("rag_theme", selected);
    localStorage.setItem("rag_locale", "vi");
    sessionStorage.setItem("rag_token", "screenshot");
    sessionStorage.setItem("rag_user", "demo@example.com");
    document.documentElement.dataset.theme = selected;
  }, { theme });
}

async function capture(page, name) {
  await page.screenshot({ path: path.join(shots, name), animations: "disabled" });
}

mkdirSync(shots, { recursive: true });
const buildEnv = { ...process.env, NEXT_PUBLIC_API_URL: apiUrl, NEXT_PUBLIC_MOCK_AUTH: "1" };
const build = spawnSync(process.execPath, [nextBin, "build"], { cwd: root, env: buildEnv, stdio: "inherit" });
if (build.status !== 0) process.exit(build.status ?? 1);

await new Promise((resolve) => mock.listen(4020, "127.0.0.1", resolve));
const app = spawn(process.execPath, [nextBin, "start", "-p", "3200"], { cwd: root, env: buildEnv, stdio: "ignore" });
let browser;

try {
  await waitFor(`${apiUrl}/health`);
  await waitFor(appUrl);
  browser = await chromium.launch({ executablePath: chromePath, headless: true });

  for (const theme of ["light", "dark"]) {
    for (const [viewportName, viewport] of Object.entries(viewports)) {
      const login = await browser.newPage();
      await prepare(login, theme, viewport);
      await login.goto(`${appUrl}/login`, { waitUntil: "domcontentloaded" });
      await login.waitForSelector('input[type="password"]');
      await capture(login, `login-${theme}-${viewportName}.png`);
      await login.close();

      const chat = await browser.newPage();
      await prepare(chat, theme, viewport);
      await chat.goto(`${appUrl}/`, { waitUntil: "domcontentloaded" });
      await chat.waitForSelector("textarea");
      await capture(chat, `chat-empty-${theme}-${viewportName}.png`);

      await chat.fill("textarea", "Doanh thu tăng bao nhiêu?");
      await chat.click('button:has-text("Gửi")');
      await chat.waitForSelector('button:has-text("vantara_annual_report")', { timeout: 10000 });
      await chat.click('button:has-text("vantara_annual_report")');
      await chat.waitForSelector('[role="dialog"]');
      await capture(chat, `chat-answer-sources-${theme}-${viewportName}.png`);
      await chat.close();

      const docsUploading = await browser.newPage();
      await prepare(docsUploading, theme, viewport);
      await docsUploading.route("**/documents", async (route) => {
        if (route.request().method() === "POST") {
          await new Promise((resolve) => setTimeout(resolve, 3500));
          await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
        } else {
          await route.continue();
        }
      });
      await docsUploading.goto(`${appUrl}/documents`, { waitUntil: "domcontentloaded" });
      await docsUploading.waitForSelector('input[type="file"]', { state: "attached" });
      await docsUploading.setInputFiles('input[type="file"]', {
        name: "new_report.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("screenshot upload"),
      });
      await docsUploading.waitForSelector('label:has-text("Đang tải lên")');
      await capture(docsUploading, `documents-uploading-${theme}-${viewportName}.png`);
      await docsUploading.close();

      const docsReady = await browser.newPage();
      await prepare(docsReady, theme, viewport);
      await docsReady.goto(`${appUrl}/documents`, { waitUntil: "domcontentloaded" });
      await docsReady.waitForSelector('table tbody tr');
      await capture(docsReady, `documents-ready-${theme}-${viewportName}.png`);
      await docsReady.close();
    }
  }
} finally {
  await browser?.close();
  app.kill("SIGTERM");
  await new Promise((resolve) => mock.close(resolve));
}

const files = [
  "login",
  "chat-empty",
  "chat-answer-sources",
  "documents-uploading",
  "documents-ready",
].flatMap((name) =>
  ["light", "dark"].flatMap((theme) =>
    ["desktop", "mobile"].map((viewport) => `${name}-${theme}-${viewport}.png`),
  ),
);
writeFileSync(path.join(shots, "manifest.json"), `${JSON.stringify(files, null, 2)}\n`, "utf8");
process.stdout.write(`${files.length} screenshots written to ${shots}\n`);

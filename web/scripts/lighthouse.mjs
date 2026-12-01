import { spawn, spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launch as launchChrome } from "chrome-launcher";
import lighthouse from "lighthouse";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const nextBin = path.join(root, "node_modules", "next", "dist", "bin", "next");
const apiUrl = "http://127.0.0.1:4010";
const appUrl = "http://127.0.0.1:3100";
const chromePath = process.env.CHROME_PATH ?? "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";

function json(response, status, body) {
  response.writeHead(status, { "Content-Type": "application/json" });
  response.end(JSON.stringify(body));
}

const mock = createServer((request, response) => {
  const url = request.url ?? "";
  if (url === "/health") return json(response, 200, { ok: true, ready: true });
  if (url === "/auth/login") return json(response, 200, { token: "lighthouse", user: { id: "u1", email: "demo@example.com" } });
  if (url === "/auth/me") return json(response, 200, { id: "u1", email: "demo@example.com" });
  if (url === "/documents") return json(response, 200, []);
  if (url === "/stats") {
    return json(response, 200, {
      documents_ready: 7,
      chunks: 31,
      chat_model: "mock",
      embed_model: "mock",
      calls_today: 0,
      call_limit: 30,
    });
  }
  return json(response, 404, { code: "not_found", message: "mock route missing" });
});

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

const buildEnv = {
  ...process.env,
  NEXT_PUBLIC_API_URL: apiUrl,
  NEXT_PUBLIC_MOCK_AUTH: "1",
};

const types = spawnSync(process.execPath, [path.join(root, "scripts", "generate-types.mjs")], {
  cwd: root,
  env: buildEnv,
  stdio: "inherit",
});
if (types.status !== 0) process.exit(types.status ?? 1);

const build = spawnSync(process.execPath, [nextBin, "build"], { cwd: root, env: buildEnv, stdio: "inherit" });
if (build.status !== 0) process.exit(build.status ?? 1);

await new Promise((resolve) => mock.listen(4010, "127.0.0.1", resolve));

const app = spawn(process.execPath, [nextBin, "start", "-p", "3100"], { cwd: root, env: buildEnv, stdio: "ignore" });
let chrome;

try {
  await waitFor(`${apiUrl}/health`);
  await waitFor(appUrl);
  chrome = await launchChrome({
    chromePath,
    chromeFlags: ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage"],
  });

  const results = {};
  for (const route of ["/login", "/"]) {
    const run = await lighthouse(`${appUrl}${route}`, {
      port: chrome.port,
      output: "json",
      logLevel: "error",
      onlyCategories: ["performance", "accessibility", "best-practices", "seo"],
      disableStorageReset: true,
    });
    const lhr = run.lhr;
    const categories = Object.fromEntries(
      Object.entries(lhr.categories).map(([name, category]) => [name, Math.round((category.score ?? 0) * 100)]),
    );
    const metrics = Object.fromEntries(
      ["first-contentful-paint", "largest-contentful-paint", "total-blocking-time", "cumulative-layout-shift"].map((id) => [
        id,
        lhr.audits[id]?.displayValue ?? lhr.audits[id]?.numericValue ?? null,
      ]),
    );
    const failures = (lhr.categories.accessibility?.auditRefs ?? [])
      .map((ref) => lhr.audits[ref.id])
      .filter((audit) => audit && audit.score !== null && audit.score < 1)
      .map((audit) => ({
        id: audit.id,
        title: audit.title,
        score: audit.score,
        elements: (audit.details?.items ?? []).map((item) => ({
          selector: item?.node?.selector ?? null,
          snippet: item?.node?.snippet ?? item?.node?.nodeLabel ?? null,
        })),
      }));
    results[route] = { categories, metrics, failures };
  }

  writeFileSync(path.join(root, "lighthouse.json"), `${JSON.stringify(results, null, 2)}\n`, "utf8");
  process.stdout.write(`${JSON.stringify(results, null, 2)}\n`);
} finally {
  await chrome?.kill();
  app.kill("SIGTERM");
  await new Promise((resolve) => mock.close(resolve));
}

# PROJECT_SUMMARY.md — evidence-based input for a CV

## 0. Metadata

| Field | Value | Evidence |
|---|---|---|
| Project name | RAG Chatbot | `README.md:1` |
| Repo URL | [OWNER: ...] | no remote URL in tracked files |
| Stage | Runs locally; deployment pack prepared, not verified live | `README.md:11-16`, `README_DEPLOY.md:2-4`, `render.yaml:1-36`, `web/vercel.json:1-5`; no post-deploy report found (`git ls-files \| Select-String 'deploy.*report\|postdeploy\|production'` -> 0 matches, command output) |
| README deployment wording | README says web/API are "deployed"; treated as an unverified claim because no live URL, deploy log or post-deploy report is tracked | `README.md:6-7` vs command above |
| Development approach | Code was produced with AI coding agents under the owner's direction; owner's actual role is [OWNER: ...] | task instruction; no commit-level authorship detail in `git log` |
| Generated | 2026-11-30 (system date) | session date |
| Discovery mode | Offline only; Cohere: 0 calls; LlamaParse: 0 calls; API-dependent suites were not re-run | task constraint; counters in `bench/reports/20261128T154447Z.md:41` and `compare_out/report.json:14-20` |
| Git history | 2 commits, first 2026-11-14, last 2026-11-29; no timeline inferred from a single commit | `git log --oneline --date=short -30`, `git rev-list --count HEAD` output |
| Report age | Newest provider-dependent eval is timestamp `20261128T234645746984`; age on 2026-11-30 = 2026-11-30 − 2026-11-28 = 2 days (derived from stored timestamp and system date) | `eval/reports/20261128T234645746984_dataset_hard.md:3` |

Report timestamps used (all MEASURED file/timestamp facts):

| Report | Timestamp / file mtime | Evidence |
|---|---|---|
| `eval/reports/20261128T234645746984_dataset_hard.md` | `20261128T234645746984` | report line 3 |
| `eval/reports/20261117T004402289268_dataset_hard.md`, `eval/baseline_hard.json` | `20261117T004402289268`; `2026-11-17T00:44:02` | report line 3; JSON `updated_at` |
| `eval/reports/20261127T182452540519_dataset.md` | `20261127T182452540519` | report line 3 |
| `eval/baseline.json` | `2026-11-16T19:43:48` | JSON `updated_at` |
| `bench/reports/20261123T140709Z.md` / `.json` | MD `20261123T140709Z`; JSON meta `20261123T140111Z` | MD line 1; JSON `meta.timestamp_utc` |
| `bench/reports/20261123T135310Z.md` | `20261123T135310Z` | MD line 1 |
| `bench/reports/20261128T154139Z.md`, `bench/parser_measurements.json` | `20261128T154139Z`; file mtime 2026-11-28 23:41:39 | MD line 1; file metadata command |
| `bench/reports/20261128T154447Z.md`, `bench/baseline_parsers.json` | MD `20261128T154447Z`; JSON meta `20261128T154406Z` | MD line 1; JSON `timestamp_utc` |
| `bench/cold_path.json` | file mtime 2026-11-27 23:12:44 | file metadata command |
| `bench/perf_before.json`, `bench/perf_after.json` | file mtimes 2026-11-27 18:06:32 / 18:29:02 | file metadata command |
| `web/lighthouse.json`, `web/contrast.json`, `web/bundle-size.json` | file mtimes 2026-11-27 22:43:15 / 2026-11-28 23:46:13 / 2026-11-28 20:48:01 | file metadata command |
| `compare_out/report.json` | `2026-11-28T16:22:02Z` | JSON `meta.generated_utc` |

## 1. One-liner and pitch

**One-liner (25 words max):** Local-first Vietnamese/English RAG chatbot over uploaded documents, with numbered citations, streaming answers and stored evaluation evidence. (`README.md:3`, `src/chain.py:24-40`, `backend/chat.py:72-119`)

**Pitch:** The project answers questions over uploaded documents in Vietnamese and English and cites source files and pages (`README.md:3`, `web/components/Markdown.tsx:39-56`). It separates a FastAPI SSE backend from a Next.js UI, with local BGE embeddings in Chroma and Cohere for answer generation (`README.md:5-9`, `src/chain.py:43-65`). The repo stores offline evaluation, benchmark and accessibility reports so claims can be checked rather than assumed (`eval/reports/`, `bench/reports/`, `web/lighthouse.json`, `web/contrast.json`).

## 2. Problem and intended users

| Item | Statement | Evidence |
|---|---|---|
| Problem | Asking questions over uploaded documents while citing source files/pages and streaming answers | `README.md:3` |
| Scope note | Documents and questions are sent to third-party AI services; sensitive uploads are discouraged | `README.md:33` |
| Intended users | [OWNER: name the intended users; README does not identify them] | `README.md:3` |

## 3. Features that exist

| Feature | What it does | Evidence |
|---|---|---|
| RAG chat with numbered citations | Retrieves k=4 chunks, prompts "answer only from context" / "I don't know", asks for `[filename]` citations; sources carry `name`, `page`, `score` | `src/chain.py:24-40`, `backend/rag.py:18-37`, `src/config.py:36`, `web/components/Markdown.tsx:39-56` |
| Multi-format ingestion, routing, fallback | `.md/.txt` local; MarkItDown for PDF/Office/html/csv/json/xml; LlamaParse for PDF when key and page limit allow; falls back to MarkItDown on key/page/exception/no-pages; parse cache keyed by SHA1 + backend | `src/config.py:39-80`, `src/parser.py:43-74`, `src/parser.py:254-293`, `src/markdown.py:32-40` |
| Document management | SQLite `documents` table, active SHA256 unique index, `parsing/embedding/ready/failed` states, one-worker submit/run, sha256 dedup, delete with shared-file protection, reparse swaps vectors | `src/db.py:22-52`, `src/upload.py:108-209`, `backend/api.py:97-187` |
| Auth | Shared `APP_PASSWORD`, HMAC-SHA256 signed token (`sid`, `iat`, `exp`), `hmac.compare_digest`, 12-hour TTL, 401 on protected routes | `backend/auth.py:14-69`, `backend/settings.py:27-35`, `tests/test_api.py:112-141` |
| Rate limits and call budget | Session deque limit (default 10 per 60 s) plus daily counter (default `LLM_CALL_LIMIT=1000`); failures emit SSE `session_limit` / `daily_limit` | `backend/settings.py:47-49`, `backend/state.py:48`, `backend/state.py:130-172`, `backend/chat.py:23-42` |
| Streaming responses | SSE `sources`, `token`, `done` (latency/TTFT), `error`; UI buffers split frames and supports abort | `backend/chat.py:45-119`, `backend/schemas.py:19-40`, `web/lib/sse.ts:11-46`, `web/components/ChatView.tsx:96-131` |
| Web UI | Login, chat, sources drawer, documents upload/polling/retry/reparse/delete, Markdown viewer, stopwatch/status, theme, vi/en i18n | `web/app/login/page.tsx:20-34`, `web/components/ChatView.tsx:69-260`, `web/components/DocumentsView.tsx:49-93`, `web/components/SourceDrawer.tsx:8-43`, `web/lib/i18n.ts:101-238` |
| Evaluation suite | `retrieval`, `answer`, `all` stages; cached runs, budgets, thresholds, stored JSON/CSV/MD reports; two curated question files | `eval/run_eval.py:26-54`, `eval/run_eval.py:64-80`, `eval/dataset.jsonl`, `eval/dataset_hard.jsonl` |
| Benchmark suite | Ingest/retrieval/sweep/e2e, parser scale, single-core contention, cost projection, parser comparison | `bench/run_bench.py:59-66`, `bench/reports/20261123T140709Z.md:1-88`, `bench/reports/20261128T154139Z.md:1-100`, `bench/compare_parsers.py:41-45` |

## 4. Architecture

```mermaid
flowchart LR
  U[Browser: Next.js UI] -->|login, upload, chat| A[FastAPI API]
  A --> W[SQLite worker: parse + chunk]
  W --> P[MarkItDown / LlamaParse + parse cache]
  W --> C[Chroma local vectors]
  A --> R[Retriever: BGE embeddings, k=4]
  R --> C
  R --> L[Cohere answer generation]
  L -->|SSE sources/token/done| U
```

Data flow (6 lines):

1. Browser logs in with shared password and stores token in memory plus `sessionStorage`. (`README_DEPLOY.md:6`, `web/lib/auth.ts:1-18`)
2. Browser uploads a file; API writes by sha256 and queues a background worker. (`src/upload.py:48-53`, `src/upload.py:108-153`)
3. Worker routes parser, caches converted Markdown, splits chunks and writes Chroma vectors. (`src/config.py:62-80`, `src/parser.py:254-309`, `src/ingest.py:54-58`)
4. Chat request reserves a call budget and builds history from the last turns. (`backend/state.py:139-154`, `backend/rag.py:9-15`)
5. Retriever reads local vectors and sends context plus prompt to Cohere. (`src/chain.py:24-40`, `backend/rag.py:18-37`)
6. API streams sources/tokens; UI renders `[n]` citations into a source drawer. (`backend/chat.py:72-119`, `web/components/Markdown.tsx:39-56`)

| Component | Technology | Responsibility | Evidence |
|---|---|---|---|
| Web | Next.js, React, Tailwind | Chat, documents, auth guard, i18n, themes | `web/package.json:17-43`, `web/app/page.tsx:5-12` |
| API | FastAPI, uvicorn, SSE | Auth, chat, documents, stats, security headers | `backend/api.py:46-187`, `requirements-api.txt:1-3` |
| Retrieval | Local BGE embeddings + Chroma | Embed, persist, similarity search | `src/chain.py:43-65`, `src/config.py:31-38` |
| Generation | Cohere `command-a-03-2025` | Grounded answers at temperature 0 | `src/config.py:31`, `src/config.py:91-100` |
| Parsing | MarkItDown, optional LlamaParse, pypdf | Route, convert, cache, page markers | `src/parser.py:209-309`, `requirements.txt:7-11` |
| Persistence | SQLite WAL, Chroma, sha256 upload store | Document state, vectors, dedup | `src/db.py:22-74`, `src/upload.py:48-53` |
| Ops pack | Docker, Render, Vercel | Container and deployment descriptors only | `Dockerfile:1-20`, `render.yaml:1-36`, `web/vercel.json:1-5` |

Code size (MEASURED by `git ls-files` filtered to `.py/.ts/.tsx/.mjs/.js/.md/.json/.yml`, excluding `node_modules`, `.venv`, caches, generated files, lockfiles, reports, screenshots, storage, DB and `.opencode`/`.impeccable`; line count via `Get-Content | Measure-Object -Line`): Python 56 files / 9,895 lines; TSX 19 / 1,489; TS 12 / 602; MJS 7 / 494; JSON 10 / 493; MD 8 / 277; YAML 1 / 36; total 113 files / 13,286 lines (command output; derived: 113 = 56+19+12+7+10+8+1 files, 13,286 = 9,895+1,489+602+494+493+277+36 lines).

## 5. Tech stack (exact pinned versions)

| Layer | Exact version | Evidence |
|---|---|---|
| Python runtime | 3.12.7 | `Dockerfile:1`, `README.md:9` |
| Node runtime | 24.11.1 | `README.md:9`, `.nvmrc` |
| langchain | 1.4.9 | `requirements.txt:1` |
| langchain-cohere | 0.6.0 | `requirements.txt:2` |
| langchain-huggingface | 1.2.3 | `requirements.txt:3` |
| langchain-chroma | 1.1.0 | `requirements.txt:4` |
| langchain-text-splitters | 1.1.3 | `requirements.txt:5` |
| sentence-transformers | 6.3.0 | `requirements.txt:6` |
| llama-cloud | 2.19.0 | `requirements.txt:7` |
| python-dotenv | 1.0.0 | `requirements.txt:8` |
| pypdf | 6.16.1 | `requirements.txt:9` |
| streamlit | 1.51.0 | `requirements.txt:10` |
| markitdown[pdf,docx,pptx,xlsx] | 0.1.9 | `requirements.txt:11` |
| fastapi / uvicorn | 0.165.0 / 0.54.0 | `requirements-api.txt:2-3` |
| pytest / httpx | 9.1.1 / 0.29.0 | `requirements-dev.txt:2,4` |
| python-docx / openpyxl / python-pptx / reportlab / psutil | 1.2.0 / 3.1.5 / 1.0.2 / 5.1.2 / 7.1.0 | `requirements-dev.txt:5-9` |
| next / react / react-dom / lucide-react | 16.4.6 / 19.3.1 / 19.3.1 / 1.82.0 | `web/package.json:18-21` |
| tailwindcss / @tailwindcss/postcss / postcss | 4.3.5 / 4.3.5 / 8.5.34 | `web/package.json:30,39-40` |
| typescript / @types/node / vitest | 6.0.3 / 26.6.11 / 5.1.2 | `web/package.json:31,42` |
| eslint / eslint-config-next / lighthouse | 10.15.0 / 16.4.6 / 13.6.0 | `web/package.json:35-37` |
| playwright-core / chrome-launcher | 1.65.1 / 1.2.3 | `web/package.json:34,38` |

## 6. Engineering decisions and trade-offs

| Decision | Alternatives considered | Why | Evidence |
|---|---|---|---|
| Local BGE embeddings + Chroma instead of hosted embeddings/vector DB | Hosted embeddings or managed vector service | Keeps embeddings local; guard rejects index built with a different embed model | `README.md:3,8`, `src/config.py:103-113`, `src/chain.py:43-65`, `tests/test_guard.py` |
| Chunk size 800 / overlap 100 / k=4 | Sweep of 400/800/1200, overlap 50/100/200, k 3/4/6 | Sweep stored; top-ranked k=4 row uses 400/100 in that run, current config uses 800/100 | `src/config.py:34-38`, `bench/bench_config.json:2-7`, `bench/reports/20261123T140709Z.md:34-48` |
| Parser routing with fallback | Single.parser or mandatory LlamaParse | Model/cost/quota trade-off: non-PDF local, PDF only with key and page cap, fallback otherwise | `src/config.py:62-80`, `src/parser.py:254-293`, `bench/reports/20261128T154447Z.md:25-34` |
| Cache converted Markdown and eval answers | Re-convert/re-call each run | Cache hit makes zero converter calls; one cached answer eval used 0 LLM calls / 42 cache hits | `src/parser.py:43-74`, `tests/test_convert_security.py:193-216`, `eval/reports/20261117T004402289268_dataset_hard.md:57` |
| SSE streaming and chunk-split parser in UI | Single JSON response | Streams sources/tokens/done; tests cover frames split across chunks; stop/abort supported | `backend/chat.py:72-119`, `web/lib/sse.ts:11-46`, `web/tests/sse.test.ts:4-23` |
| SQLite WAL state + background worker | Synchronous in-request parsing | States, dedup, reconcile and failed-job isolation are testable | `src/db.py:22-74`, `src/upload.py:108-209`, `tests/test_upload.py:21-46` |
| Split web/API deployment pack | One monolith | Independent Vercel web build and Render/Docker API descriptor; not proof of live deploy | `README_DEPLOY.md:2-4`, `render.yaml:1-36`, `Dockerfile:1-20` |

## 7. Quality and evaluation

Datasets (all synthetic/curated, not real user documents):

| Dataset | Cases | Types | Evidence |
|---|---|---|---|
| `eval/dataset.jsonl` | 27 (MEASURED by file lines 1-27) | fact, number, multi, followup, oos, trap, pdf cases | `eval/dataset.jsonl:1-27`, `eval/run_eval.py:34-47` |
| `eval/dataset_hard.jsonl` | 42 (MEASURED by file lines 1-42; 38 answerable + 4 OOS, 38 = 42 − 4) | fact, paraphrase, reasoning, calc, multi, trap, outdated, disambig, table, footnote, followup, oos | `eval/dataset_hard.jsonl:1-42`, `eval/reports/20261128T234645746984_dataset_hard.md:17-45` |

| Metric | Value | Label | Dataset / conditions | Source |
|---|---|---|---|---|
| hit@4 | 0.684 | MEASURED | `dataset_hard`, 42 cases / 38 retrieval cases, k=4, local BGE small, index fingerprint `f2d30b30...`, local machine; threshold >=0.9 FAIL | `eval/reports/20261128T234645746984_dataset_hard.md:3-25,49-74` |
| page-hit@4 | 0.000 | MEASURED | `dataset_hard`, 12 page cases, same run | `eval/reports/20261128T234645746984_dataset_hard.md:24-25,30-45` |
| hit@4 (older run) | 0.974 | MEASURED | `dataset_hard`, same 42 cases but different index fingerprint `f5c60a0f...`, cached answer run | `eval/reports/20261117T004402289268_dataset_hard.md:15-26` |
| answer_accuracy | 0.9473684210526315 | MEASURED | `dataset_hard`, 42 cases, cached answer stage: 0 LLM calls / 42 cache hits, model `command-a-03-2025` | `eval/baseline_hard.json:3,20`; conditions `eval/reports/20261117T004402289268_dataset_hard.md:3-17,57-58` |
| citation_accuracy | 0.9736842105263158 | MEASURED | same cached answer stage | `eval/baseline_hard.json:3,23` |
| refusal_accuracy | 1.0 | MEASURED | same cached answer stage | `eval/baseline_hard.json:3,21` |
| overall_pass_rate | 0.9523809523809523 | MEASURED | same cached answer stage | `eval/baseline_hard.json:3,24` |
| hit@4 | 1.000 | MEASURED | `dataset`, 27 cases / 15 retrieval cases, 5 PDF cases skipped as missing source, same model | `eval/reports/20261127T182452540519_dataset.md:3-26,41-49` |
| e2e correctness | 0.9259259259259259 | MEASURED | bench e2e, n=27 = 4+3+3+4+4+4+5 (sum of stored `by_type` counts), 28/35 calls | `bench/reports/20261123T140709Z.md:7,79-88`; `bench/reports/20261123T140709Z.json` `suites[3].by_type` |
| Lighthouse /login and /: performance / accessibility / best-practices / SEO | 100 / 100 / 96 / 100 on each route | MEASURED | mock auth + loopback mock API, headless Chrome, no real providers | `web/lighthouse.json:2-31`, `web/scripts/lighthouse.mjs:11-13,20-36,50-54,74-87`, `README_DEPLOY.md:8` |
| Contrast | 0 failures; 24 pairs pass (12 per theme, required 4.5) | MEASURED | token-pair check in light and dark themes; derived 24 = 12 × 2 from stored rows | `web/contrast.json:2-269`, `web/scripts/contrast.mjs:37-77` |

Automated test counts (MEASURED, current offline commands; tests were listed/collected, not executed this session): 76 pytest cases (`python -m pytest --collect-only -q` output "76 tests collected in 6.31s") and 3 vitest cases in 2 files (`npx vitest list` output). Evidence: `tests/`, `web/tests/sse.test.ts`, `web/tests/i18n.test.ts`.

Caveat: the evaluation questions are synthetic/curated by the owner (fictional company fixtures; `README.md:18` calls fixtures synthetic) and tuning used these same files: stored sweeps list both dataset filenames and baseline files were updated from these reports (`bench/reports/20261123T140709Z.json` `meta.datasets`, `eval/baseline.json:2`, `eval/baseline_hard.json:2`, `eval/reports/20261117T004402289268_dataset_hard.md:3-57`). The corpus is small; the latest hard-set retrieval run FAILS its own threshold, so no "high accuracy" claim is supported.

## 8. Performance and cost facts

All performance numbers are local-machine measurements (Windows 11, Intel64 CPU, 12 physical / 16 logical cores, 15.68 GB RAM, Python 3.12.7, CPU embeddings) from stored reports unless labeled ESTIMATED. (`bench/reports/20261123T140709Z.json:2-27`, `bench/reports/20261128T154447Z.json:2-27`)

| Metric | Value | Label | Conditions / dataset | Source and timestamp |
|---|---|---|---|---|
| Retrieval k=4 p50 / p95 / p99 / qps | 53.071 ms / 89.846 ms / 117.170 ms / 17.47 | MEASURED | synthetic `dataset.jsonl` + `dataset_hard.jsonl`, 53 questions in suite config, local CPU embed share 0.948 | `bench/reports/20261123T140709Z.md:26-32,5`; JSON meta `20261123T140111Z` |
| Retrieval k=4 p95, earlier stored run | 172.467 ms | MEASURED | same curated datasets, local CPU; stored baseline only, threshold FAIL >150 ms | `bench/reports/20261123T135310Z.md:1-15` |
| E2E total p50 / p95; TTFT p95 | 1.2850161000096705 s / 5.486080490017773 s; 2.1663990400062167 s | MEASURED | bench e2e, n=27 derived above, 28/35 calls | `bench/reports/20261123T140709Z.md:7,66-88` |
| API cold path: start->ready / first token / done | 13488.3 ms / 14378.4 ms / 20765.2 ms | MEASURED | local uvicorn cold start, 1 chat call, 0 LlamaParse calls | `bench/cold_path.json:2-20`, `bench/cold_path.py:11-36` |
| Warm chat TTFT / total | 870.6 ms / 7257.4 ms | MEASURED | same local cold-path script, 515 token events | `bench/cold_path.json:13-16` |
| Page-citation split | whole-file page_hit 0.000 vs per-page split 0.917; overhead 1.583x | MEASURED | 4 PDF page cases, local parser benchmark | `bench/reports/20261128T154139Z.md:47-48,91` |
| Single-core contention p95 ratio | 3.371 | MEASURED | 60 s CPU-affinity benchmark, 1 worker, threshold 3.0 FAIL; multi-core ratio 1.160 | `bench/reports/20261128T154139Z.md:6,52-60,93-100` |
| Parser pages: all / auto / saved | 1180.0 / 480.0 / 700.0 (stored 59.3%) | ESTIMATED | 100-document scenario (40% pdf/12 pages, 30% docx/8, 20% pptx/20, 10% xlsx/6); pptx/xlsx page counts are estimates; prices not set, so no money estimate | `bench/reports/20261128T154447Z.md:4-23`, `bench/baseline_parsers.json:2,87-107`; formula 1180.0 − 480.0 = 700.0; 700.0 / 1180.0 = 59.3% (stored extra) |
| Peak RSS / memory headroom | 729.3 MB / 64.4% | MEASURED | local cost scenario, memory limit 2048 MB | `bench/reports/20261128T154447Z.md:18`; formula (2048 − 729.3) / 2048 = 64.4% (stored extra) |
| Bundle gzip: /login and / | 144.5 KiB / 150.9 KiB total | MEASURED | local `next start` build, gzip level 9 | `web/bundle-size.json:2-29`, `web/scripts/bundle-size.mjs:8-16,55-65` |
| Legacy Streamlit cold render | 10987.7 ms (after) vs 24181.3 ms (before) | MEASURED | local `AppTest` probe; historical before/after files, not the current API path | `bench/perf_after.json:2-4`, `bench/perf_before.json:2-4` |

## 9. Security and privacy measures actually covered

| Measure | Test / evidence | Scope note |
|---|---|---|
| Auth on protected routes; health public | `tests/test_api.py:112-141` | Shared password, not per-user accounts (`backend/auth.py:14-69`) |
| CORS restricted to configured origin | `tests/test_api.py:192-205`, `backend/api.py:53-58` | Origin configured via `WEB_ORIGIN` (`backend/settings.py:36-41`) |
| Upload validation reused by API | `tests/test_upload.py:14-21`, `tests/test_api.py:204-206`, `src/upload.py:21-45` | Extension/size/path-like filename checks; no content scanning test found |
| URL / SSRF-style input rejection before conversion | `tests/test_convert_security.py:14-20,61-78`, `src/parser.py:119-144` | Offline test blocks network connects; local-path allowlist |
| Rate-limit and warmup SSE error events | `tests/test_api.py:162-189`, `backend/chat.py:23-42` | Collection only; suites not executed this session |
| Secrets handling | Keys are env-only; production fails fast without password/secret; web client receives only public API base URL | No key values in this file; secrets patterns were applied to this file before finalizing. Evidence `src/config.py:83-88`, `backend/settings.py:32-35`, `README_DEPLOY.md:7` |
| Security headers | `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, CSP set in middleware | No dedicated header test found; `backend/api.py:63-70` |

Known gaps: `PRODUCTION_READINESS.md` and `DEPLOY_CHECKLIST.md` are not present in tracked files (search command in section 0); therefore no gap can be sourced from them. Other evidenced gaps: `render.yaml:21,35` sets `LLAMAPARSE_API_KEY` and `DAILY_CALL_LIMIT`, while code reads `LLAMA_CLOUD_API_KEY` and `LLM_CALL_LIMIT` (`src/config.py:29`, `backend/state.py:48`) — deployed overrides are UNVERIFIED. No monitoring/alerting config among tracked files (`git ls-files | Select-String 'monitor|alert|sentry|grafana'` -> 0 matches). Third-party processing notice at `README.md:33`.

## 10. Challenges and lessons (STAR)

| Situation | Task | Action | Result | Evidence |
|---|---|---|---|---|
| Hard-set retrieval was strong in an earlier cached run but the latest index changed. | Report the current state honestly. | Compared stored reports and baseline deltas instead of quoting the older 0.974. | Latest hit@4 0.684, 12 regressions >0.05 (count of comma-separated names in report line 72), threshold FAIL, exit 1; table/footnote hit@4 0.000. | `eval/reports/20261117T004402289268_dataset_hard.md:23-26`; `eval/reports/20261128T234645746984_dataset_hard.md:15-26,49-74` |
| Page-level citations matter for PDF answers. | Decide whether per-page splitting is worth the cost. | Measured whole-file vs per-page conversion in the parser benchmark. | page_hit 0.000 -> 0.917 with 1.583x overhead; trade-off documented, not hidden. | `bench/reports/20261128T154139Z.md:47-48,91` |
| Provider calls and parsing can dominate cost. | Keep repeated evaluations and parsing cheap. | Cached conversions and cached answers; routed non-PDF formats locally. | Cache-hit test makes zero converter calls; one eval used 0 LLM calls / 42 cache hits; 700 of 1180 pages ESTIMATED saved in the cost scenario. | `tests/test_convert_security.py:193-216`, `eval/reports/20261117T004402289268_dataset_hard.md:57`, `bench/reports/20261128T154447Z.md:12-18` |
| Single CPU degraded chat during ingest. | Check whether the API remains responsive. | Benchmarked 60 s of ingest with CPU affinity and recorded queue waits. | p95 ratio 3.371 vs threshold 3.0 FAIL; isolation of parsing/embedding recommended but not applied. | `bench/reports/20261128T154139Z.md:6,52-60,93-94` |
| Early local retrieval p95 exceeded the 150 ms threshold. | Tune without changing the product goal. | Stored a sweep of chunk sizes, overlaps, models and k, then re-measured. | p95 172.467 ms -> 89.846 ms in stored reports; sweep and config retained; no percentage claim made. | `bench/reports/20261123T135310Z.md:4-15`, `bench/reports/20261123T140709Z.md:5,26-48` |

## 11. Limitations and not done

- No verified live deployment, users, feedback or revenue evidence; stage is local runs plus a deployment pack (`README_DEPLOY.md:2-4`; search command in section 0).
- Auth uses one shared password, not per-user accounts (`backend/auth.py:14-69`, `backend/settings.py:32-35`).
- Small synthetic/curated corpus; tuning and evaluation used the same datasets (`eval/dataset.jsonl`, `eval/dataset_hard.jsonl`, section 7 caveat).
- English embedding model `BAAI/bge-small-en-v1.5` despite the Vietnamese/English UI (`src/config.py:32`, `README.md:3`).
- Latest hard retrieval threshold FAIL and page-hit@4 0.000 (`eval/reports/20261128T234645746984_dataset_hard.md:24-25,51-52`).
- Env-name mismatch between deploy config and code (`render.yaml:21,35` vs `src/config.py:29`, `backend/state.py:48`).
- No monitoring/alerting config found in tracked files (command in section 9); global absence UNVERIFIED.
- `compare_out/report.md:35,40` records no comparison files and "low confidence (n=0)" for parser verdict.
- Provider-dependent suites were not re-run; all such evidence is stored-report evidence with the ages listed in section 0.

## 12. CLAIMS LEDGER

| ID | CV-safe wording | Evidence | Strength | Caveat to explain |
|---|---|---|---|---|
| L1 | Built a local-first RAG pipeline with BGE embeddings, Chroma and grounded Cohere answers. | `README.md:3,8`, `src/chain.py:24-65` | strong | Small synthetic corpus; no production traffic |
| L2 | Implemented FastAPI SSE chat with sources, token, done and error events. | `backend/chat.py:45-119`, `backend/schemas.py:19-40` | strong | Not verified under live load |
| L3 | Built a Next.js UI with numbered citations, a source drawer, vi/en i18n and themes. | `web/components/Markdown.tsx:39-56`, `web/components/SourceDrawer.tsx:8-43`, `web/lib/i18n.ts:101-238` | strong | UI audits used mock auth |
| L4 | Engineered parser routing across 3 modes with fallback and a parse cache. | `src/config.py:57-80`, `src/parser.py:43-74,254-293` | strong | Deploy key name mismatch (section 9) |
| L5 | Implemented SQLite document state, background worker, dedup, delete and reparse. | `src/db.py:22-74`, `src/upload.py:108-209` | strong | Local state, not a scaled service |
| L6 | Added HMAC-signed shared-password auth, CORS and security headers. | `backend/auth.py:14-69`, `backend/api.py:53-70` | strong | Shared password, not per-user auth |
| L7 | Added session and daily call budgets with SSE limit errors. | `backend/state.py:130-172`, `tests/test_api.py:162-189` | medium | `DAILY_CALL_LIMIT` env not read by code |
| L8 | Authored an offline test suite: 76 pytest cases collected and 3 vitest cases listed. | `pytest --collect-only -q`, `npx vitest list` output; `tests/`, `web/tests/` | strong | Collection only; not executed this session |
| L9 | Measured hit@4 0.684 on a 42-question curated benchmark; threshold FAIL. | `eval/reports/20261128T234645746984_dataset_hard.md:17-25,49-52` | strong | Synthetic data; tuned on same datasets |
| L10 | Stored an answer evaluation with answer_accuracy 0.9473684210526315 on the curated hard set. | `eval/baseline_hard.json:2,20`, `eval/reports/20261117T004402289268_dataset_hard.md:57` | medium | Cached answers, 0 live LLM calls in that run |
| L11 | Measured local retrieval p95 89.846 ms at k=4. | `bench/reports/20261123T140709Z.md:5,31`; meta `20261123T140111Z` | medium | Local CPU, synthetic questions |
| L12 | Measured Lighthouse performance and accessibility 100 on two mock-auth routes. | `web/lighthouse.json:2-31`, `web/scripts/lighthouse.mjs:50-54` | medium | Mock auth, not live deployment |
| L13 | Verified 24 token contrast pairs with 0 failures. | `web/contrast.json:2-269` | strong | Token pairs only, not full UI audit |
| L14 | Estimated 700 pages saved of 1180 in a 100-document parser scenario. | `bench/reports/20261128T154447Z.md:12-18` | medium | ESTIMATED; no prices set, not money saved |
| L15 | Measured 3.371x p95 contention on one CPU during ingest and flagged the threshold failure. | `bench/reports/20261128T154139Z.md:6,52-60,93-100` | strong | Local CPU-affinity simulation only |

## 13. DO NOT CLAIM

- "100% accuracy" or "95% accurate" without the words "on a 42-question curated benchmark" and the stored metric value.
- "Production system", "deployed to users", "N users", "revenue" or "live URL" — no post-deploy evidence exists (section 0).
- Money saved, "59.3% cost reduction" or "cheaper by X%" — the report says prices were not set (`bench/reports/20261128T154447Z.md:4,12`).
- "Reduced latency by X%" without naming both stored reports and their conditions; only raw before/after values are stored (section 8).
- "Reduced retriever latency" as a general fact — latest hard retrieval hit@4 regressed and failed its threshold (section 7).
- "PDF page citations work" without noting page-hit@4 0.000 in the latest hard run and the split overhead (sections 7-8).
- "Parser comparison validated LlamaParse" — `compare_out/report.md:35,40` says n=0, no comparison.
- "Tests pass" — only collect-only/list results were produced this session (section 7).
- Any claim that evaluated data is real customer data; it is synthetic/curated (section 7).
- Any secret value, key or masked key; only variable names are documented.

## 14. CV bullet drafts and headlines

Headline A: Local-first RAG chatbot with streaming citations, offline evaluation and a Next.js/FastAPI stack. (`README.md:3-9`, section 7)
Headline B: AI-assisted full-stack RAG prototype: Chroma retrieval, SSE answers, parser routing and measured quality/cost trade-offs. (`src/chain.py:43-65`, `backend/chat.py:72-119`, `bench/reports/`)

- Built a FastAPI SSE chat endpoint streaming numbered citations, validated by 76 collected pytest tests (MEASURED). [L2,L8]
- Implemented a Next.js citation drawer and vi/en UI; Lighthouse accessibility 100 on mock-auth routes (MEASURED). [L3,L12]
- Engineered MarkItDown/LlamaParse routing across 3 parser modes with cache fallback (MEASURED). [L4]
- Built an evaluation harness over a 42-question curated benchmark; hit@4 0.684 (MEASURED, stored report). [L9]
- Profiled local retrieval p95 89.846 ms (MEASURED, synthetic corpus) and 3.371x single-core contention (MEASURED). [L11,L15]
- Estimated 700 pages saved in a 100-document parser scenario (ESTIMATED, no prices set). [L14]

## 15. Interview prep

1. **Is this production?** No verified live deployment, users or revenue; local runs plus Vercel/Render descriptors only (`README.md:11-16`, `README_DEPLOY.md:2-4`, `render.yaml:1-36`).
2. **Why local embeddings?** The repo keeps BGE embeddings in Chroma and guards against index/model mismatch (`src/chain.py:43-65`, `tests/test_guard.py`).
3. **How are citations produced?** Prompt requests `[filename]`; retrieved sources carry page/score and the UI turns `[n]` into a drawer (`src/chain.py:24-40`, `backend/rag.py:18-37`, `web/components/Markdown.tsx:39-56`).
4. **Why two parsers?** Cost/quota trade-off: non-PDF local, PDF via LlamaParse only with key and page cap, otherwise MarkItDown; cache avoids re-conversion (`src/config.py:62-80`, `src/parser.py:254-293`).
5. **What did evaluation show?** Latest hard retrieval hit@4 0.684 and FAIL; older cached answer run had answer_accuracy 0.9473684210526315 (`eval/reports/20261128T234645746984_dataset_hard.md`, `eval/baseline_hard.json:20`).
6. **Are those accuracy numbers generalizable?** No: synthetic curated corpus, tuned on the same files, small index (`eval/dataset_hard.jsonl`, section 7 caveat).
7. **What performance work was measured?** Retrieval p95 89.846 ms at k=4, earlier 172.467 ms; cold path start-to-ready 13488.3 ms (`bench/reports/20261123T140709Z.md:31`, `bench/reports/20261123T135310Z.md:11`, `bench/cold_path.json:9`).
8. **What remains unfixed?** Env-name mismatch, single-core contention FAIL, no monitoring config, no comparison samples (`render.yaml:21,35`, `backend/state.py:48`, `bench/reports/20261128T154139Z.md:93-100`, `compare_out/report.md:35`).

## 16. OWNER-TO-FILL checklist

- [OWNER: your exact role — what you designed, decided, reviewed vs AI-generated implementation]
- [OWNER: project duration and dates; git commits alone do not establish effort]
- [OWNER: team size and whether anyone else contributed]
- [OWNER: deployed URL and deployment date, if any; none is evidenced here]
- [OWNER: real user feedback, usage numbers or support tickets, if any]
- [OWNER: which metrics you personally reproduced and on what machine]
- [OWNER: resolved env-name mismatch and monitoring gap, if done]
- [OWNER: any non-code artefacts such as tickets, designs or demos]

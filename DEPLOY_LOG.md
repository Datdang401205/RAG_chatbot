# Free deploy feasibility log

Date: 2026-11-30

## Scope

- Goal: free-tier demo with Vercel Hobby + Render Free, without changing paid/default deployment behavior.
- Profile: `DEPLOY_PROFILE=free`.
- Repo visibility: private.

## Evidence

### Retrieval parity

- Baseline: `hit@4 = 1.0`, `15` available cases, `7.69 s`; report `bench/reports/quality-baseline.json`.
- FastEmbed ONNX: `hit@4 = 1.0` on the same `15` cases; report `bench/reports/quality-fastembed.json`.
- Cases requiring `tests/data/q3_sales_report.pdf` were filtered because that fixture is not in the repo.

### Candidate b — FastEmbed ONNX

- Image: `rag-chatbot-free:latest`, `432.6 MB`.
- Health ready: `25.33 s`.
- Idle RSS: `69.9 MB`.
- Peak RSS: `510.4 MB`.
- `40`-chunk ingest did not finish within `300 s` at `0.1 CPU`; status remained `embedding`.
- Query sample: `p50 = 7900.1 ms`, `p95 = 27294.9 ms`.
- OOM: `false`.
- Result: rejected because peak RSS exceeds the `400 MB` candidate gate.

### Candidate c — Cohere embeddings

- Image: `rag-chatbot-cohere:latest`, `258.9 MB`.
- Health ready: `11.25 s`.
- Idle RSS: `64.1 MB`.
- Peak RSS: `157.2 MB`.
- Baked `40`-chunk synthetic seed; no ingest upload.
- One query: `715.7 ms`.
- OOM: `false`.
- Result: selected.

## API call accounting

- Cohere calls used before benchmarking: `1` for building `bench/cohere-seed` with `FREE_EMBED_BACKEND=cohere`.
- First c benchmark attempt failed before embedding (`Embedding model changed`) and used `0` calls.
- Final c benchmark used `1` call for the single query embedding.
- Part A total: `2/2` real Cohere calls.
- Post-deploy allowance: `3` calls max.
- LlamaParse calls: `0`.

## Fixes recorded

- `python-multipart==0.0.9` pinned in API/dev requirements for local FastAPI startup.
- `fastembed==0.8.1` isolated in `requirements-free.txt`; `fastembed==0.7.4` conflicts with `pillow==12.3.0`.
- Free profile uses shell env over `.env` so cloud runtime settings are not silently overridden.
- `DISABLE_WARMUP=1` now reports `/health` ready while still warming on first use.
- Upload timeout raised to `300 s` for `0.1 CPU` Render simulation.
- Trial quota errors now map to `trial_quota`; ordinary `429` remains `provider_429`.
- Benchmark harness supports `--env-file`, `--skip-upload`, `--queries`, and `--override` for no-secret command lines.

## Validation

- Python: `82 passed`, `2 existing freshness warnings`.
- Web: `lint`, `typecheck`, `test` (`7 tests`) passed.
- Render `render` CLI missing; Blueprint validation/deploy is GUIDED.
- Render Free docs captured: `0.1 CPU / 512 MB`, spin-down after `15 min`, about `1 min` wake, `750` instance hours/month, ephemeral filesystem, no disk/shell/scaling, rollbacks only to the two most recent deploys.
- `gitleaks` and `trufflehog` missing; custom tree/history scan found `0` real secrets.
- Scanner reported `6` worktree and `6` history false positives (variable names/UI strings); `.env` has `4` assignments but is ignored and absent from history.
- `git diff --check` clean apart from CRLF normalization warnings; benchmark reports are ignored.

## Gates

- Gate 1: explicit `yes` before commit/push/resource creation — not given.
- Gate 2: `secrets set` — not given.
- Gate 3: deploy approval — not given.
- No cloud resource has been created.

# Free-tier deploy guide

## Scope

- Web: Vercel Hobby (`web/` root).
- API: Render Free web service (`render.free.yaml`).
- Profile: `DEPLOY_PROFILE=free`; paid/default files (`render.yaml`, `Dockerfile`, `requirements-api.txt`) remain unchanged except the API/dev `python-multipart` pin.
- Demo data is synthetic; no customer data or production documents are included.

## Backend decision

- Candidate b (`Dockerfile.free`, FastEmbed ONNX `BAAI/bge-small-en-v1.5`) reached retrieval parity but exceeded the memory gate: `510.4 MB` peak vs `400 MB` target.
- Candidate c (`Dockerfile.cohere`, Cohere `embed-v4.0`) is selected:
  - image: `258.9 MB`
  - health ready: `11.25 s`
  - idle RSS: `64.1 MB`
  - peak RSS: `157.2 MB`
  - one query: `715.7 ms`
  - OOM: `false`
- Decision rule applied: choose the option within `512 MB` RAM with no OOM and acceptable retrieval parity; otherwise stop.

## Free plan limits that matter

- Render Free compute: `0.1 CPU / 512 MB RAM`.
- Spins down after `15 min` without traffic; next request takes about `1 min` to wake.
- Local filesystem is ephemeral: uploads, SQLite, and Chroma data disappear on redeploy, restart, or spin-down.
- `750 Free instance hours` per workspace per calendar month; unused hours do not roll over.
- No persistent disks, no scaling, no one-off jobs, no shell access, and outbound traffic volume is monitored.
- Rollback is available only to the two most recent previous deploys.
- Cohere trial references checked: `1,000 API calls/month`, `2,000 Embed inputs/min`, `20 Chat req/min`; check current Cohere terms before commercial use.

## Demo limits

- Uploads: max `2 MB` per file, `3` uploaded documents, `10` parsed pages.
- Parser: MarkItDown only; LlamaParse is disabled in the free profile.
- Memory: `MEMORY_LIMIT_MB=512`; capacity checks return `503 memory_pressure` before ingesting when free memory is insufficient.
- Seed documents are locked (`403 sample_locked`) and restored from the baked seed on every cold start.
- `/health` exposes `profile`, `ephemeral`, `seed_docs`, `uploads_enabled`.

## Local verification

```powershell
& ".venv\Scripts\python.exe" -m pytest -q
cd web
npm run lint
npm run typecheck
npm test
npm run build
```

Docker memory harness:

```powershell
docker build -f Dockerfile.cohere -t rag-chatbot-cohere:latest .
& ".venv\Scripts\python.exe" bench/run_memory.py --image rag-chatbot-cohere:latest --label cohere-512m --skip-upload --queries 1 --env-file .env --override DEPLOY_PROFILE=free --override FREE_EMBED_BACKEND=cohere --override EMBED_MODEL=cohere/embed-v4.0 --override MAX_UPLOAD_MB=2 --override MAX_PARSE_PAGES=10 --override PARSER_MODE=markitdown --override TEMP_DIR=/tmp/rag-free --override FREE_SEED_DIR=/opt/rag-free/seed
```

- Never put secrets on command lines.
- `--env-file .env` supplies `COHERE_API_KEY`; overrides are non-secret values that win over local `.env` settings.
- Benchmark reports are written to `bench/reports/` and are gitignored.

## Deploy steps

### Gate 1 — code approval

- Required: explicit `yes` before any commit, push, or resource creation.
- No commit, push, or cloud resource has been created yet.

### Vercel Hobby

1. Import the repo and set root directory to `web`.
2. Build command: `npm run build`.
3. Environment variables: `NEXT_PUBLIC_API_URL=/api/backend` and `API_PROXY_TARGET=https://<render-service>.onrender.com`.
4. Do not add `COHERE_API_KEY`, `INVITE_CODE`, `DATABASE_URL`, or `TOKEN_SECRET` to `NEXT_PUBLIC_*`.

### Render Free

1. Create a Blueprint from `render.free.yaml`; choose region Singapore and Free plan.
2. Dashboard secrets: `INVITE_CODE`, `DATABASE_URL` (external Postgres such as Neon/Supabase for persistent user accounts), `TOKEN_SECRET`, `COHERE_API_KEY`. (`WEB_ORIGIN` is not needed; the browser calls the API through the Vercel proxy.)
3. Do not set `LLAMAPARSE_API_KEY`; it is unused and disabled in the free profile.
4. Verify `/health` reports `ready: true`, `profile: "free"`, `ephemeral: true`, `seed_docs: true`, `uploads_enabled: true`.
5. Rollback: Dashboard → Deploys → Rollback → Rollback to this deploy; only the two most recent previous deploys are eligible.

### Gate 2 — secrets

- Required message: `secrets set`.
- Verify presence only; never print or paste values.

### Gate 3 — deploy

- Required: explicit deploy approval before running any deploy step.
- Stop and report on `401`, `404`, `429`, OOM, or health failure.

## Post-deploy smoke

- Open the Vercel URL; register an account with the invite code and sign in.
- Ask one seeded question and verify a citation appears.
- Upload one small `.txt` file; confirm the temporary-upload notice.
- Reload `/health` after a cold start; confirm seeded documents are restored.
- Keep post-deploy real Cohere calls within the remaining budget (`3` calls max).

## Cost safety

- Stop immediately if a paid plan, persistent disk, or paid add-on would be created.
- No force-push, remote deletion, or real-data migration is authorized.
- If both memory candidates fail, stop and report rather than changing the product scope.

# Deploy
Free-tier demo: see `FREE_DEPLOY.md` and `DEPLOY_LOG.md`; do not create resources before the documented gates.
Vercel root: `web/`; build: `npm run build`; env: `NEXT_PUBLIC_API_URL=/api/backend`, `API_PROXY_TARGET=https://<render-service>.onrender.com`.
Render: create from `render.yaml`; set `INVITE_CODE`, `DATABASE_URL` (optional if using persistent disk SQLite), `COHERE_API_KEY`, `LLAMAPARSE_API_KEY`; `WEB_ORIGIN` is no longer required for browser CORS.
Copy local `chroma_db/` and `storage/` into `/data` once after the persistent disk is attached.
API dependency set: `requirements-api.txt` excludes Streamlit test tooling.
Auth token lives in memory plus `sessionStorage`; closing the tab signs the user out, reducing XSS persistence risk.
Do not put secrets in `NEXT_PUBLIC_*`; the browser only gets the public API base URL.
Lighthouse uses `NEXT_PUBLIC_MOCK_AUTH=1` with a loopback mock API and never touches real chat providers.
Manual smoke uses the real backend and no mocks; stop and report on `401`, `404`, or `429`.
Extra libs: `typescript`/`@types/*` for typecheck, `@tailwindcss/postcss` for Tailwind v4, `eslint-config-next` for Next lint, `httpx` for FastAPI TestClient; `chrome-launcher`, `playwright-core`, `pixelmatch`, `pngjs`, `lighthouse` for evidence scripts.
Commands: `python -m pytest -q tests/test_api.py`, `npm test`, `npm run typecheck`, `npm run lint`, `npm run build`, `npm run contrast`, `npm run lighthouse`.

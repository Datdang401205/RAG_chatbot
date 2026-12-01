# RAG Chatbot

Vietnamese/English RAG chatbot for asking questions over uploaded documents. It cites source files and pages, streams answers, and keeps embeddings local in Chroma.

## Architecture
- Web: Next.js 16.4.6, deployed on Vercel.
- API: FastAPI 0.165.0, deployed on Render; SSE chat, upload, stats, and Markdown/re-parse endpoints.
- Retrieval: local BGE embeddings + Chroma; MarkItDown for local parsing; optional LlamaParse for PDFs/Office; Cohere for answers.
- Runtime versions: Python 3.12.7, Node 24.11.1 (`.nvmrc`).

## Local run
1. `cp .env.example .env` and fill placeholders.
2. `python -m venv .venv && . .venv/bin/activate` (Windows: `.venv\Scripts\activate`).
3. `pip install -r requirements-dev.txt`
4. `uvicorn backend.api:app --reload --port 8000`
5. In `web/`: `npm ci && npm run dev` with `NEXT_PUBLIC_API_URL=http://localhost:8000`.

Uploaded files live in `storage/uploads/`; synthetic fixtures live in `tests/data/`. `papers/` is intentionally empty.

## Environment
| Name | Where set | Secret? | Example |
|---|---|---|---|
| `INVITE_CODE` | `.env`, Render | yes | `<invite-code>` |
| `DATABASE_URL` | `.env`, Render | yes | `postgresql://...` (optional locally; SQLite fallback) |
| `TOKEN_SECRET` | `.env`, Render | yes | `<random-secret>` |
| `COHERE_API_KEY` | `.env`, Render | yes | `<cohere-token>` |
| `LLAMA_CLOUD_API_KEY` | `.env`, Render | yes | `<llamaparse-token>` |
| `PARSER_MODE` | `.env`, Render | no | `auto` |
| `DATA_DIR` | `.env`, Render | no | `./storage/uploads` |
| `PERSIST_DIR` | `.env`, Render | no | `./chroma_db` |
| `STORAGE_DIR` | `.env`, Render | no | `./storage` |
| `NEXT_PUBLIC_API_URL` | `web/.env.local`, Vercel | no | `http://localhost:8000` |

Data-processing notice: documents and questions are processed by third-party AI services; do not upload sensitive information.

## Tests
- API/unit: `pytest -q`
- Web: `cd web && npm run typecheck && npm run lint && npm test && npm run build`
- Contrast: `cd web && npm run contrast`
- Retrieval eval: `python -m eval.run_eval --stage retrieval --dataset eval/dataset_hard.jsonl`
- API image: `docker build -t rag-api .`

## Deploy
See `README_DEPLOY.md` for Vercel and Render steps.

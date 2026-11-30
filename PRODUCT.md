# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are internal staff asking policy, handbook, and FAQ-style questions over documents they upload, in Vietnamese or English. The answer must be checkable against the source document.

## Product Purpose

Lets staff ask questions over their uploaded documents and receive streamed answers grounded in those documents, with numbered citations to the source file and page. It exists so an answer can be verified against the source instead of trusted as an untraceable response. Success means the answer is supported by the retrieved context, points to the right file/page, and withholds an answer when the corpus does not contain one.

## Positioning

Citation-first grounded answers: retrieval over local Chroma embeddings of the uploaded corpus, generation constrained to the retrieved context, and numbered `[filename]` citations that the UI turns into a source drawer with file, page, and match score. A neighboring general-purpose chatbot could not truthfully claim answers traceable to this user's uploaded files and pages.

## Operating Context

Staff sign in with a shared password, upload PDF/Word/PowerPoint/Excel/HTML/CSV/JSON/XML/Markdown/text files, and wait while a background worker parses, chunks, and embeds them. They chat against the ready documents, watch streamed tokens, open citations in a source drawer, and manage documents (retry, reparse with a different parser, delete, view Markdown). Documents and questions are processed by third-party AI services (Cohere, and LlamaParse for some PDFs); a visible notice warns against sensitive uploads. Session and daily call budgets apply. Vercel/Render descriptors exist, but no live deployment is verified.

## Capabilities and Constraints

- Web product: Next.js UI and FastAPI API with SSE chat, upload, stats, and Markdown/re-parse endpoints.
- Embeddings are local (BGE) in Chroma; a guard rejects an index built with a different embedding model.
- Parser routing: local MarkItDown for non-PDFs; LlamaParse for PDFs only when key and page cap permit; fallback to MarkItDown on missing key, page limit, exception, or no pages; parse cache keyed by SHA1 + backend.
- Generation uses Cohere `command-a-03-2025` at temperature 0, prompted to answer only from context and to say it does not know otherwise.
- Auth is a shared `APP_PASSWORD` with an HMAC-signed, 12-hour token; there are no per-user accounts.
- Vietnamese and English are both supported; Vietnamese is the default locale.
- The third-party processing notice and the no-sensitive-uploads guidance are binding product facts.
- Internal staff are the only confirmed audience.
- No verified live users, feedback, or deployment; README's "deployed" wording is not backed by a live URL or post-deploy report.

## Brand Commitments

- Name: RAG Chatbot.
- UI tagline: "Trả lời từ tài liệu của bạn" / "Answers from your documents"; metadata description: "Document question answering with citations".
- Owner-confirmed commitments: bilingual vi/en UI, visible third-party processing/no-sensitive-uploads notice, and local embeddings in Chroma.

## Evidence on Hand

- Product and architecture facts: `README.md`, `README_DEPLOY.md`, `web/app/`, `backend/`, `src/`.
- Synthetic fixtures only: `tests/data/company_handbook.md`, `tests/data/product_faq.md`, `tests/data/vantara_travel_policy_v4.md`, `tests/data/vantara_travel_policy_v3_2_ARCHIVED.md`; `papers/` is intentionally empty.
- Evaluation and quality evidence: `eval/dataset.jsonl` (27 cases), `eval/dataset_hard.jsonl` (42 cases), `eval/reports/`, `bench/reports/`, `web/lighthouse.json`, `web/contrast.json`, `web/bundle-size.json`; `PROJECT_SUMMARY.md` is an evidence-based ledger with explicit caveats.
- Absences future work must not fabricate: real customer documents, live URLs, usage numbers, user feedback, or post-deploy reports. The latest hard-set retrieval run reports hit@4 0.684 against a 0.9 threshold and page-hit@4 0.000; tuned data is synthetic and was used for tuning.

## Product Principles

1. Ground every answer in the uploaded corpus, cite file/page, and refuse when the context does not contain the answer.
2. Keep embeddings local and make third-party processing and sensitive-data risk explicit to the user.
3. Treat Vietnamese and English as first-class throughout the product.
4. Make measured, stored evidence the basis for quality claims; never substitute an older or cached result for current behavior.
5. Preserve the traceable document lifecycle—parse states, dedup, reparse, and delete—as part of answer trust.

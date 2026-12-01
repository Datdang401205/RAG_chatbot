import hmac
import json
import os
import sys
from collections.abc import AsyncIterable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from src import config, db

from backend import chat as chat_stream
from backend import documents as docs_api
from backend import users
from backend.auth import check_auth_throttle, issue_token, require_session
from backend.errors import ApiError, install as install_errors
from backend.schemas import (
    ChatIn,
    DocumentOut,
    LoginIn,
    LoginOut,
    MarkdownOut,
    RegisterIn,
    ReparseIn,
    StatsOut,
    UserOut,
)
from backend.settings import API_VERSION, settings
from backend.state import (
    Runtime,
    call_limit,
    calls_today,
    chat_model,
    embed_model,
    ready,
    runtime_dep,
    start_warmup,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    start_warmup()
    yield


app = FastAPI(
    title="RAG Chatbot API",
    version=API_VERSION,
    lifespan=lifespan,
    max_body_size=config.MAX_UPLOAD_MB * 1024 * 1024,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.web_origins),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

install_errors(app)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


@app.get("/health")
async def health() -> dict:
    return {
        "ok": True,
        "ready": ready(),
        "profile": settings.profile,
        "ephemeral": settings.ephemeral,
        "seed_docs": settings.seed_docs,
        "uploads_enabled": settings.uploads_enabled,
    }


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.post("/auth/register", response_model=LoginOut, status_code=201)
async def register(body: RegisterIn, request: Request) -> LoginOut:
    check_auth_throttle(_client_ip(request), body.email)
    if not settings.invite_code or not hmac.compare_digest(
        body.invite_code, settings.invite_code
    ):
        raise ApiError("invalid_invite", "Mã mời chưa đúng.", 403)
    if not users.validate_email(body.email):
        raise ApiError("invalid_email", "Email không hợp lệ.", 400)
    if not users.validate_password(body.password):
        raise ApiError("weak_password", "Mật khẩu phải từ 8 đến 128 ký tự.", 400)
    try:
        user = users.create_user(
            body.email,
            body.password,
            database_url=settings.database_url or None,
        )
    except users.EmailTakenError as exc:
        raise ApiError("email_taken", "Email đã được đăng ký.", 409) from exc
    token = issue_token(user["id"], user["email"])
    return LoginOut(token=token, user=UserOut(**user))


@app.post("/auth/login", response_model=LoginOut)
async def login(body: LoginIn, request: Request) -> LoginOut:
    check_auth_throttle(_client_ip(request), body.email)
    user = users.authenticate(
        body.email,
        body.password,
        database_url=settings.database_url or None,
    )
    if user is None:
        raise ApiError("incorrect_credentials", "Email hoặc mật khẩu chưa đúng.", 401)
    token = issue_token(user["id"], user["email"])
    return LoginOut(token=token, user=UserOut(**user))


@app.get("/auth/me", response_model=UserOut)
async def me(session: dict = Depends(require_session)) -> UserOut:
    return UserOut(id=session["uid"], email=session["email"])


@app.post("/chat", response_class=EventSourceResponse)
async def chat(
    body: ChatIn,
    request: Request,
    session: dict = Depends(require_session),
) -> AsyncIterable[ServerSentEvent]:
    async for event in chat_stream.stream(
        request, body, session["sid"], owner_id=session["uid"]
    ):
        yield event


@app.get("/documents", response_model=list[DocumentOut])
async def documents(session: dict = Depends(require_session)) -> list[DocumentOut]:
    return docs_api.list_all(owner_id=session["uid"])


@app.post("/documents", response_model=list[DocumentOut])
async def upload_documents(
    files: list[UploadFile],
    session: dict = Depends(require_session),
    runtime: Runtime = Depends(runtime_dep),
) -> list[DocumentOut]:
    return await docs_api.create(files, owner_id=session["uid"])


@app.delete("/documents/{doc_id}")
async def delete_document(
    doc_id: str,
    session: dict = Depends(require_session),
    runtime: Runtime = Depends(runtime_dep),
) -> dict:
    try:
        removed = docs_api.remove(doc_id, runtime.store, owner_id=session["uid"])
    except KeyError as exc:
        raise ApiError("not_found", "Document not found.", 404) from exc
    return {"deleted": True, "chunks_removed": removed}


@app.post("/documents/{doc_id}/retry", response_model=DocumentOut)
async def retry_document(
    doc_id: str,
    session: dict = Depends(require_session),
) -> DocumentOut:
    try:
        docs_api.retry(doc_id, owner_id=session["uid"])
        row = db.get_document(doc_id)
    except KeyError as exc:
        raise ApiError("not_found", "Document not found.", 404) from exc
    if row is None:
        raise ApiError("not_found", "Document not found.", 404)
    return docs_api.to_out(row)


@app.get("/documents/{doc_id}/markdown", response_model=MarkdownOut)
async def document_markdown(
    doc_id: str,
    session: dict = Depends(require_session),
) -> MarkdownOut:
    return docs_api.markdown(doc_id, owner_id=session["uid"])


@app.get("/documents/{doc_id}/markdown/download")
async def download_document_markdown(
    doc_id: str,
    session: dict = Depends(require_session),
    runtime: Runtime = Depends(runtime_dep),
) -> FileResponse:
    path, filename = docs_api.markdown_download(doc_id, owner_id=session["uid"])
    return FileResponse(path, media_type="text/markdown", filename=filename)


@app.post("/documents/{doc_id}/reparse", response_model=DocumentOut)
async def reparse_document(
    doc_id: str,
    body: ReparseIn,
    session: dict = Depends(require_session),
    runtime: Runtime = Depends(runtime_dep),
) -> DocumentOut:
    try:
        return docs_api.reparse(
            doc_id, body.backend, runtime.store, owner_id=session["uid"]
        )
    except KeyError as exc:
        raise ApiError("not_found", "Document not found.", 404) from exc


@app.get("/stats", response_model=StatsOut)
async def stats(
    session: dict = Depends(require_session),
    runtime: Runtime = Depends(runtime_dep),
) -> StatsOut:
    counts = db.stats(owner_id=session["uid"])
    chunks = int(counts.get("chunks") or 0)
    return StatsOut(
        documents_ready=int(counts.get("ready") or 0),
        chunks=chunks,
        chat_model=chat_model(),
        embed_model=embed_model(),
        calls_today=calls_today(),
        call_limit=call_limit(),
    )


if __name__ == "__main__":
    if "--export-openapi" in sys.argv:
        target = Path(__file__).with_name("openapi.json")
        target.write_text(
            json.dumps(app.openapi(), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(target)
    else:
        import uvicorn

        uvicorn.run("backend.api:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))

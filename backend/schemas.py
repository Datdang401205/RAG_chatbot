from typing import Literal

from pydantic import BaseModel, Field


class UserOut(BaseModel):
    id: str
    email: str


class RegisterIn(BaseModel):
    email: str
    password: str
    invite_code: str


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    token: str
    user: UserOut


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[Turn] = Field(default_factory=list, max_length=8)
    k: int = Field(default=4, ge=1, le=8)


class SourceEvent(BaseModel):
    n: int
    source: str
    page: int | str | None = None
    score: float
    text: str


class DoneEvent(BaseModel):
    latency_ms: float
    ttft_ms: float


class ErrorEvent(BaseModel):
    code: str
    message: str


class DocumentOut(BaseModel):
    id: str
    filename: str
    ext: str
    size_bytes: int
    n_pages: int | None = None
    n_chunks: int | None = None
    status: str
    error: str | None = None
    parser: str | None = None
    parser_note: str | None = None
    uploaded_at: str
    sample: bool = False


class ReparseIn(BaseModel):
    backend: Literal["markitdown", "llamaparse"]


class MarkdownOut(BaseModel):
    text: str
    truncated: bool = False
    parser: str | None = None
    parser_note: str | None = None


class StatsOut(BaseModel):
    documents_ready: int
    chunks: int
    chat_model: str
    embed_model: str
    calls_today: int
    call_limit: int

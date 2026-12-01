import asyncio
import time
from typing import AsyncIterable

from fastapi import Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from src import db

from backend import rag, state
from backend.errors import provider_code
from backend.schemas import ChatIn
from backend.state import Runtime

_SENTINEL = object()


def _next(iterator) -> object:
    try:
        return next(iterator)
    except StopIteration:
        return _SENTINEL


def _friendly(code: str, exc: Exception | None = None) -> str:
    if code == "provider_401":
        return "The answer service rejected its key. Please try again later."
    if code == "provider_404":
        return "The answer service is unavailable right now. Please try again later."
    if code in ("provider_429", "trial_quota"):
        return "Đã hết lượt dùng thử… / Trial quota reached. Vui lòng thử lại sau / please try again later."
    if code == "session_limit":
        return "Bạn đã gửi quá nhanh. Vui lòng chờ một chút rồi thử lại."
    if code == "daily_limit":
        return "Hôm nay đã đạt giới hạn trả lời. Vui lòng quay lại ngày mai."
    if code == "monthly_limit":
        return "Đã hết lượt dùng thử trong tháng / Monthly trial quota reached. Vui lòng thử lại sau / please try again later."
    if code == "warming_up":
        return str(exc) if exc is not None else "Mô hình đang chuẩn bị. Vui lòng thử lại sau."
    if exc is not None and "api key" in str(exc).lower():
        return "The answer service needs attention. Please try again later."
    return "Không thể trả lời lúc này. Vui lòng thử lại."


def _error(code: str, exc: Exception | None = None) -> ServerSentEvent:
    return ServerSentEvent(event="error", data={"code": code, "message": _friendly(code, exc)})


async def stream(
    request: Request,
    body: ChatIn,
    sid: str,
    runtime: Runtime | None = None,
    owner_id: str | None = None,
) -> AsyncIterable[ServerSentEvent]:
    start = time.perf_counter()
    if runtime is None:
        try:
            runtime = await asyncio.to_thread(state.wait_for_runtime)
        except (state.WarmupTimeout, state.WarmupFailed) as exc:
            yield _error("warming_up", exc)
            return

    client_ip = request.client.host if request.client else None
    allowed, blocked = state.reserve_call(sid, client_ip)
    if not allowed:
        yield _error(blocked or "rate_limited")
        return

    doc_ids: list[str] | None = None
    if owner_id is not None:
        visible = db.list_documents(statuses=("ready",), owner_id=owner_id)
        doc_ids = [row["id"] for row in visible]

    try:
        if doc_ids is not None:
            sources, context = await asyncio.to_thread(
                rag.retrieve, runtime.store, body.question, body.k, doc_ids
            )
        else:
            sources, context = await asyncio.to_thread(
                rag.retrieve, runtime.store, body.question, body.k
            )
    except Exception as exc:
        yield _error(provider_code(exc) or "retrieval_failed", exc)
        return

    events = [
        {
            "n": index,
            "source": item["name"],
            "page": item["page"],
            "score": round(item["score"], 4),
            "text": item["text"][:300],
        }
        for index, item in enumerate(sources, 1)
    ]
    yield ServerSentEvent(event="sources", data=events)

    history = rag.build_history([turn.model_dump() for turn in body.history])
    payload = {"context": context, "chat_history": history, "question": body.question}
    try:
        iterator = await asyncio.to_thread(lambda: iter(runtime.answer_chain.stream(payload)))
    except Exception as exc:
        yield _error(provider_code(exc) or "chat_failed", exc)
        return

    first_token: float | None = None
    while True:
        if await request.is_disconnected():
            return
        try:
            chunk = await asyncio.to_thread(_next, iterator)
        except Exception as exc:
            code = provider_code(exc)
            if code in ("provider_401", "provider_404", "provider_429"):
                yield _error(code, exc)
            else:
                yield _error("chat_failed", exc)
            return
        if chunk is _SENTINEL:
            break
        content = getattr(chunk, "content", chunk)
        if not content:
            continue
        now = time.perf_counter()
        if first_token is None:
            first_token = now
        yield ServerSentEvent(event="token", data=content)

    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    ttft_ms = round(((first_token or time.perf_counter()) - start) * 1000, 1)
    yield ServerSentEvent(
        event="done", data={"latency_ms": latency_ms, "ttft_ms": ttft_ms}
    )

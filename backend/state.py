import asyncio
import functools
import logging
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src import chain, config, db, upload
from backend.errors import ApiError
from backend.settings import settings

logger = logging.getLogger("rag.api")


class WarmupTimeout(Exception):
    pass


class WarmupFailed(Exception):
    pass


@dataclass
class Runtime:
    store: Any
    answer_chain: Any
    timings_ms: dict[str, float]


_process_started = time.monotonic()
_warmup_lock = threading.Lock()
_warmup_event = threading.Event()
_warmup_started = False
_warmup_runtime: Runtime | None = None
_warmup_error: Exception | None = None


def _warmup_disabled() -> bool:
    return os.getenv("DISABLE_WARMUP", "").strip().lower() in {"1", "true", "yes"}


def _call_limit() -> int:
    try:
        return max(1, int(os.getenv("LLM_CALL_LIMIT", "1000")))
    except (TypeError, ValueError):
        return 1000


@functools.lru_cache(maxsize=1)
def runtime() -> Runtime:
    timings: dict[str, float] = {}
    started = time.perf_counter()
    db.init()
    timings["db_init"] = round((time.perf_counter() - started) * 1000, 1)

    started = time.perf_counter()
    store = chain.get_vectorstore()
    timings["vectorstore"] = round((time.perf_counter() - started) * 1000, 1)

    started = time.perf_counter()
    answer_chain = chain.build_answer_chain()
    timings["answer_chain"] = round((time.perf_counter() - started) * 1000, 1)

    started = time.perf_counter()
    try:
        upload.reconcile(store, stale_minutes=0)
    except Exception as exc:
        logger.warning("reconcile failed: %s", exc)
    timings["reconcile"] = round((time.perf_counter() - started) * 1000, 1)

    logger.info("api runtime ready timings_ms=%s", timings)
    return Runtime(store=store, answer_chain=answer_chain, timings_ms=timings)


def _warmup_worker() -> None:
    global _warmup_runtime, _warmup_error
    try:
        _warmup_runtime = runtime()
    except Exception as exc:
        _warmup_error = exc
        logger.exception("api warmup failed")
    finally:
        _warmup_event.set()


def start_warmup() -> None:
    global _warmup_started
    if _warmup_disabled():
        _warmup_event.set()
        return
    with _warmup_lock:
        if _warmup_started:
            return
        _warmup_started = True
    threading.Thread(target=_warmup_worker, name="rag-warmup", daemon=True).start()


def ready() -> bool:
    if _warmup_disabled():
        return True
    return _warmup_event.is_set() and _warmup_runtime is not None


def startup_ms() -> float | None:
    if not ready():
        return None
    return round((time.monotonic() - _process_started) * 1000, 1)


def wait_for_runtime(timeout: float | None = None) -> Runtime:
    limit = settings.warmup_timeout if timeout is None else timeout
    if not _warmup_event.wait(limit):
        raise WarmupTimeout("Mô hình đang chuẩn bị quá lâu. Vui lòng thử lại sau.")
    if _warmup_error is not None:
        raise WarmupFailed("Không thể chuẩn bị mô hình. Vui lòng báo quản trị viên.")
    if _warmup_runtime is None:
        return runtime()
    return _warmup_runtime


async def runtime_dep() -> Runtime:
    try:
        return await asyncio.to_thread(wait_for_runtime)
    except (WarmupTimeout, WarmupFailed) as exc:
        raise ApiError("warming_up", str(exc), 503) from exc


_lock = threading.Lock()
_sessions: dict[str, deque[float]] = defaultdict(deque)
_ips: dict[str, deque[float]] = defaultdict(deque)
_day = {"key": "", "count": 0}
_month = {"key": "", "count": 0}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _monthly_limit() -> int:
    try:
        return max(1, int(os.getenv("FREE_MONTHLY_CALL_BUDGET", "1000")))
    except (TypeError, ValueError):
        return 1000


def reserve_call(sid: str, ip: str | None = None) -> tuple[bool, str | None]:
    now = time.monotonic()
    key = _today()
    month = _month_key()
    with _lock:
        bucket = _sessions[sid]
        while bucket and now - bucket[0] > settings.session_window:
            bucket.popleft()
        if len(bucket) >= settings.session_limit:
            return False, "session_limit"
        if config.FREE_PROFILE and ip:
            ip_bucket = _ips[ip]
            while ip_bucket and now - ip_bucket[0] > settings.session_window:
                ip_bucket.popleft()
            if len(ip_bucket) >= settings.session_limit:
                return False, "session_limit"
        if _day["key"] != key:
            _day.update(key=key, count=0)
        if _day["count"] >= _call_limit():
            return False, "daily_limit"
        if config.FREE_PROFILE:
            if _month["key"] != month:
                _month.update(key=month, count=0)
            if _month["count"] >= _monthly_limit():
                return False, "monthly_limit"
        bucket.append(now)
        if config.FREE_PROFILE and ip:
            _ips[ip].append(now)
        _day["count"] += 1
        if config.FREE_PROFILE:
            _month["count"] += 1
        return True, None


def monthly_calls() -> int:
    month = _month_key()
    with _lock:
        return _month["count"] if _month["key"] == month else 0


def calls_today() -> int:
    key = _today()
    with _lock:
        return _day["count"] if _day["key"] == key else 0


def chat_model() -> str:
    return config.COHERE_MODEL


def embed_model() -> str:
    return config.EMBED_MODEL


def call_limit() -> int:
    return _monthly_limit() if config.FREE_PROFILE else _call_limit()

from fastapi import Request

from src import config
from backend.errors import ApiError


def rss_mb() -> float:
    try:
        import psutil

        return psutil.Process().memory_info().rss / 1024 / 1024
    except Exception:
        pass
    try:
        for line in open("/proc/self/status", encoding="utf-8"):
            if line.startswith("VmRSS:"):
                return float(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def memory_limit_mb() -> int:
    return int(config.MEMORY_LIMIT_MB)


def ensure_capacity() -> None:
    if not config.FREE_PROFILE:
        return
    ceiling = memory_limit_mb() * 0.8
    if rss_mb() > ceiling:
        raise ApiError(
            "memory_pressure",
            "Bộ nhớ demo đang đầy. Vui lòng thử lại sau / Demo memory is full. Please try again later.",
            503,
        )


def ensure_upload_slot(request: Request | None = None) -> None:
    if not config.FREE_PROFILE:
        return
    from src import db

    if db.count_uploads() >= config.MAX_UPLOADED_DOCS:
        raise ApiError(
            "upload_limit",
            f"Demo chỉ nhận tối đa {config.MAX_UPLOADED_DOCS} tài liệu tải lên / Demo allows at most {config.MAX_UPLOADED_DOCS} uploaded documents.",
            413,
        )

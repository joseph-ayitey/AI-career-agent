"""Fixed-window rate limits for sign-in, sign-up and password reset.

Counts live in Redis. If Redis is down, requests are allowed (logged), so an outage of
the counter never locks everyone out.
"""

import logging
import time
from typing import Protocol

from fastapi import Request

from app.config import get_settings

log = logging.getLogger(__name__)


class Limiter(Protocol):
    def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Count one attempt. False when the limit for this window is already used up."""
        ...


class RedisLimiter:
    def __init__(self) -> None:
        import redis

        self.redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)

    def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        bucket = f"rl:{key}:{int(time.time()) // window_seconds}"
        try:
            pipe = self.redis.pipeline()
            pipe.incr(bucket)
            pipe.expire(bucket, window_seconds)
            count, _ = pipe.execute()
        except Exception:  # noqa: BLE001 - fail open, see module docstring
            log.warning("Rate limiter unavailable; allowing the request")
            return True
        return int(count) <= limit


class MemoryLimiter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        bucket = f"{key}:{int(time.time()) // window_seconds}"
        self.counts[bucket] = self.counts.get(bucket, 0) + 1
        return self.counts[bucket] <= limit


_limiter: Limiter | None = None


def get_limiter() -> Limiter:
    global _limiter
    if _limiter is None:
        _limiter = RedisLimiter()
    return _limiter


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

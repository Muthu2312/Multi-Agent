"""Redis client wrapper with health probes and rate-limit support."""

from __future__ import annotations

import time
from collections import defaultdict

import redis.asyncio as aioredis

from app.core.config import get_settings

_redis_client: aioredis.Redis | None = None
_redis_backoff_until: float = 0.0
_in_memory_rate_buckets: dict[str, list[float]] = defaultdict(list)


def get_redis_client() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        timeout = 3.0 if settings.redis_url.startswith("rediss://") else 0.3
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
    return _redis_client


async def check_redis_health() -> tuple[bool, str]:
    try:
        client = get_redis_client()
        pong = await client.ping()
        return bool(pong), "connected" if pong else "no pong"
    except Exception as exc:
        return False, str(exc)


async def check_rate_limit(key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Sliding-window rate limiter using Redis, falling back to in-memory in isolated local dev."""
    global _redis_backoff_until
    now = time.time()
    if now >= _redis_backoff_until:
        try:
            client = get_redis_client()
            pipe = client.pipeline()
            window_start = now - window_seconds
            redis_key = f"ratelimit:{key}"
            pipe.zremrangebyscore(redis_key, 0, window_start)
            pipe.zadd(redis_key, {f"{now}": now})
            pipe.zcard(redis_key)
            pipe.expire(redis_key, window_seconds)
            results = await pipe.execute()
            count = int(results[2])
            remaining = max(0, limit - count)
            return count <= limit, remaining
        except Exception:
            _redis_backoff_until = now + 30.0

    bucket = [ts for ts in _in_memory_rate_buckets[key] if ts > now - window_seconds]
    bucket.append(now)
    _in_memory_rate_buckets[key] = bucket
    count = len(bucket)
    return count <= limit, max(0, limit - count)

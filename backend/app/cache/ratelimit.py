"""Per-device fixed-window rate limits (turns/minute, turns/day) — enforced
before any model call (architecture.md §10)."""

import uuid

from redis.asyncio import Redis

from app.cache import keys
from app.core.errors import RateLimited


class RateLimiter:
    def __init__(self, redis: Redis, per_minute: int, per_day: int) -> None:
        self._redis = redis
        self._per_minute = per_minute
        self._per_day = per_day

    async def check_and_count(self, device_id: uuid.UUID) -> None:
        minute_key = keys.rate_minute(device_id)
        day_key = keys.rate_day(device_id)
        pipe = self._redis.pipeline()
        pipe.incr(minute_key)
        pipe.expire(minute_key, 120)
        pipe.incr(day_key)
        pipe.expire(day_key, 172_800)
        minute_count, _, day_count, _ = await pipe.execute()
        if int(minute_count) > self._per_minute:
            raise RateLimited(f"minute limit {self._per_minute} exceeded")
        if int(day_count) > self._per_day:
            raise RateLimited(f"day limit {self._per_day} exceeded")

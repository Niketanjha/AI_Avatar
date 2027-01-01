"""Per-device daily token budgets (architecture.md §10 cost controls).
Checked before the turn; actual usage added after. Over budget → polite
refusal, audited as over_budget."""

import uuid

from redis.asyncio import Redis

from app.cache import keys
from app.core.errors import BudgetExceeded


class BudgetService:
    def __init__(self, redis: Redis, daily_token_budget: int) -> None:
        self._redis = redis
        self._daily = daily_token_budget

    async def check(self, device_id: uuid.UUID) -> None:
        raw = await self._redis.get(keys.budget_day(device_id))
        if raw is not None and int(raw) >= self._daily:
            raise BudgetExceeded(f"daily budget {self._daily} tokens reached")

    async def add_usage(self, device_id: uuid.UUID, tokens: int) -> None:
        if tokens <= 0:
            return
        key = keys.budget_day(device_id)
        pipe = self._redis.pipeline()
        pipe.incrby(key, tokens)
        pipe.expire(key, 172_800)
        await pipe.execute()

import uuid
from typing import cast

import pytest
from redis.asyncio import Redis

from app.cache.idempotency import ClaimStatus, IdempotencyStore
from app.cache.ratelimit import RateLimiter
from app.core.errors import BudgetExceeded, RateLimited
from app.services.budget import BudgetService
from tests.fakes import FakeRedis


def _redis() -> Redis:
    return cast(Redis, FakeRedis())


async def test_idempotency_lifecycle() -> None:
    store = IdempotencyStore(_redis())
    device = uuid.uuid4()

    first = await store.claim(device, "t1")
    assert first.status == ClaimStatus.CLAIMED

    second = await store.claim(device, "t1")
    assert second.status == ClaimStatus.IN_FLIGHT

    await store.record_done(device, "t1", {"outcome": "ok", "sentences": ["hi"]})
    third = await store.claim(device, "t1")
    assert third.status == ClaimStatus.DONE
    assert third.payload == {"outcome": "ok", "sentences": ["hi"]}


async def test_idempotency_release_allows_retry() -> None:
    store = IdempotencyStore(_redis())
    device = uuid.uuid4()
    await store.claim(device, "t1")
    await store.release(device, "t1")
    again = await store.claim(device, "t1")
    assert again.status == ClaimStatus.CLAIMED


async def test_rate_limiter_minute_window() -> None:
    limiter = RateLimiter(_redis(), per_minute=3, per_day=100)
    device = uuid.uuid4()
    for _ in range(3):
        await limiter.check_and_count(device)
    with pytest.raises(RateLimited):
        await limiter.check_and_count(device)


async def test_rate_limiter_day_window() -> None:
    limiter = RateLimiter(_redis(), per_minute=1000, per_day=2)
    device = uuid.uuid4()
    await limiter.check_and_count(device)
    await limiter.check_and_count(device)
    with pytest.raises(RateLimited):
        await limiter.check_and_count(device)


async def test_budget_blocks_when_spent() -> None:
    budget = BudgetService(_redis(), daily_token_budget=100)
    device = uuid.uuid4()
    await budget.check(device)
    await budget.add_usage(device, 150)
    with pytest.raises(BudgetExceeded):
        await budget.check(device)


async def test_budget_ignores_other_devices() -> None:
    budget = BudgetService(_redis(), daily_token_budget=100)
    await budget.add_usage(uuid.uuid4(), 500)
    await budget.check(uuid.uuid4())  # different device unaffected

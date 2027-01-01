"""Chat service pre-checks and idempotent replay — the paths that don't need
Postgres. The full streaming path is covered by the live eval suite and the
persona-node graph tests."""

import uuid
from typing import Any, cast

import pytest
from redis.asyncio import Redis

from app.cache.idempotency import IdempotencyStore
from app.cache.ratelimit import RateLimiter
from app.core.errors import BudgetExceeded, MessageTooLarge, RateLimited, TurnInFlight
from app.core.settings import Settings
from app.schemas.chat import ChatRequestBody
from app.services.budget import BudgetService
from app.services.chat import ChatService
from tests.fakes import FakeRedis


class FakeRegistry:
    loaded = True

    def get(self, persona_id: str) -> Any:
        return None

    def enabled(self) -> list[Any]:
        return []

    def enabled_ids(self) -> list[str]:
        return []


def _service(
    *,
    per_minute: int = 100,
    daily_budget: int = 1_000_000,
    redis: FakeRedis | None = None,
) -> ChatService:
    r = cast(Redis, redis or FakeRedis())
    settings = Settings(jwt_secret="x", anthropic_api_key="x")
    return ChatService(
        db=cast(Any, None),  # pre-check/replay paths never touch the DB
        registry=cast(Any, FakeRegistry()),
        graph=cast(Any, None),
        engine=cast(Any, None),
        audit=cast(Any, None),
        idempotency=IdempotencyStore(r),
        rate_limiter=RateLimiter(r, per_minute, 10_000),
        budget=BudgetService(r, daily_budget),
        memory=cast(Any, None),
        settings=settings,
    )


def _body(turn_id: str = "turn-unittest-1", message: str = "hello there") -> ChatRequestBody:
    return ChatRequestBody(turn_id=turn_id, message=message)


async def test_oversize_message_rejected_before_anything() -> None:
    service = _service()
    with pytest.raises(MessageTooLarge):
        await service.prepare_turn(uuid.uuid4(), _body(message="x" * 5000), uuid.uuid4())


async def test_rate_limit_enforced() -> None:
    service = _service(per_minute=1)
    device = uuid.uuid4()
    # First call passes pre-checks then fails later (db None) — claim released.
    with pytest.raises(Exception):  # noqa: B017 — anything past pre-checks is fine
        await service.prepare_turn(device, _body("turn-rate-1"), uuid.uuid4())
    with pytest.raises(RateLimited):
        await service.prepare_turn(device, _body("turn-rate-2"), uuid.uuid4())


async def test_budget_enforced() -> None:
    redis = FakeRedis()
    service = _service(daily_budget=10, redis=redis)
    device = uuid.uuid4()
    await BudgetService(cast(Redis, redis), 10).add_usage(device, 50)
    with pytest.raises(BudgetExceeded):
        await service.prepare_turn(device, _body(), uuid.uuid4())


async def test_in_flight_turn_conflicts() -> None:
    redis = FakeRedis()
    service = _service(redis=redis)
    device = uuid.uuid4()
    store = IdempotencyStore(cast(Redis, redis))
    await store.claim(device, "turn-busy-123")  # simulate a running turn
    with pytest.raises(TurnInFlight):
        await service.prepare_turn(device, _body("turn-busy-123"), uuid.uuid4())


async def test_done_turn_replays_without_model_call() -> None:
    redis = FakeRedis()
    service = _service(redis=redis)
    device = uuid.uuid4()
    conversation_id = str(uuid.uuid4())
    store = IdempotencyStore(cast(Redis, redis))
    await store.claim(device, "turn-done-123")
    await store.record_done(
        device,
        "turn-done-123",
        {
            "conversation_id": conversation_id,
            "persona_id": "english_tutor",
            "outcome": "ok",
            "sentences": ["Hello!", "Nice to see you."],
            "usage": {"input_tokens": 1},
        },
    )

    ctx = await service.prepare_turn(device, _body("turn-done-123"), uuid.uuid4())
    assert ctx.replay_payload is not None

    chunks = [chunk async for chunk in service.stream_turn(ctx)]
    joined = "".join(chunks)
    assert '"replayed": true' in joined
    assert joined.count("event: sentence") == 2
    assert "event: done" in joined
    assert conversation_id in joined


async def test_failed_prepare_releases_claim() -> None:
    redis = FakeRedis()
    service = _service(redis=redis)
    device = uuid.uuid4()
    with pytest.raises(Exception):  # noqa: B017 — db is None → fails after claim
        await service.prepare_turn(device, _body("turn-release-1"), uuid.uuid4())
    # Claim must have been released so a retry can proceed to the same failure
    # (not TurnInFlight).
    with pytest.raises(Exception) as excinfo:
        await service.prepare_turn(device, _body("turn-release-1"), uuid.uuid4())
    assert not isinstance(excinfo.value, TurnInFlight)
